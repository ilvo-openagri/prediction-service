"""Main module to initialize the Prediction API and run the application."""

# Standard library imports
import json
import logging
import os
import tempfile
from datetime import datetime
from copy import deepcopy

# Third-party imports
from dotenv import load_dotenv
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
import uvicorn

# Local imports
from engines.parcels import ParcelFinderEngine
from engines.coloradobeetle import ColoradoBeetleEngine
from localapi.httpapi import HttpApi
from remoteapis.gbif import GbifApi, CountryCode
from structures.emergence import HistoricEmergence, Emergence
from mappers import EmergenceMapper


class PredictionApi(HttpApi):
    """Prediction API for agricultural pest emergence dates and related data."""

    def __init__(
        self,
        title: str,
        welcome_message: str,
        api_keys: dict,
        coloradobeetle_engine: ColoradoBeetleEngine,
        parcel_finder_engine: ParcelFinderEngine,
        emergence_mapper: EmergenceMapper,
        gbif_api: GbifApi,
    ):
        """Initialize the PredictionApi with configuration parameters.
        Args:
            title (str): Title of the API.
            welcome_message (str): Welcome message for the root endpoint.
            api_keys (dict): Mapping of API keys to user names for authentication.
            coloradobeetle_engine (ColoradoBeetleEngine): Instance of the ColoradoBeetleEngine for emergence calculations.
            parcel_finder_engine (ParcelFinderEngine): Instance of the ParcelFinderEngine for parcel data.
            emergence_mapper (EmergenceMapper): Instance of the EmergenceMapper for mapping emergence data.
            gbif_api (GbifApi): Instance of the GbifApi for accessing GBIF data.
        """
        super().__init__(title, welcome_message, api_keys)
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)

        self._coloradobeetle_engine = coloradobeetle_engine
        self._parcel_finder_engine = parcel_finder_engine
        self._emerge_mapper = emergence_mapper
        self._gbif_api = gbif_api

        self._endpoints = [
            {
                "function": self._get_historic_emergence,
                "method": "GET",
                "path": "/api/v1/{species}/emergence/historic",
                "response_model": HistoricEmergence,
            },
            {
                "function": self._get_future_emergence,
                "method": "GET",
                "path": "/api/v1/{species}/emergence",
                "response_model": Emergence,
            },
            {
                "function": self._get_potato_fields_heatmap_tiff,
                "method": "GET",
                "path": "/api/v1/potato-fields/heatmap.tiff",
                "response_model": None,
            },
            {
                "function": self._get_detection_count_heatmap_geojson,
                "method": "GET",
                "path": "/api/v1/potato-fields/detection-count-heatmap.geojson",
                "response_model": None,
            },
            {
                "function": self._get_emergence_prediction_heatmap_geojson,
                "method": "GET",
                "path": "/api/v1/potato-fields/emergence-prediction-heatmap.geojson",
                "response_model": None,
            },
            {
                "function": self._get_first_detection_heatmap_geojson,
                "method": "GET",
                "path": "/api/v1/potato-fields/first-detection-heatmap.geojson",
                "response_model": None,
            },
            {
                "function": self._get_detection_timeseries_graph,
                "method": "GET",
                "path": "/api/v1/potato-fields/detection-timeseries.png",
                "response_model": None,
            },
            {
                "function": self._get_emergence_conditions_timeseries_graph,
                "method": "GET",
                "path": "/api/v1/potato-fields/emergence-conditions-timeseries.png",
                "response_model": None,
            },
        ]

    @staticmethod
    def _remove_temp_file(path: str):
        """Best-effort cleanup for temporary response files."""
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def start(self):
        """Start the API server and register endpoints."""
        super().start()
        # Start the FastAPI server
        uvicorn.run(self.app, host="0.0.0.0", port=8000)

    def register_endpoints(self):
        """Register all application-specific endpoints."""
        for endpoint in self._endpoints:
            if endpoint["method"] == "POST":
                self.register_post_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "GET":
                self.register_get_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "DELETE":
                self.register_delete_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                    response_model=endpoint["response_model"],
                )
            elif endpoint["method"] == "PUT":
                self.register_put_endpoint(
                    endpoint["path"],
                    endpoint["function"],
                )

    def _get_historic_emergence(
        self, latitude: float, longitude: float, year: int, radius: int = 1000
    ) -> HistoricEmergence:
        """Handler for the GET /api/v1/{species}/emergence/historic endpoint.
        Returns:
            HistoricEmergence: A data model containing the emergence date and surrounding parcels.
        """
        logging.info(
            "Received request for historic emergence date for location (%s, %s) and year %s",
            latitude,
            longitude,
            year,
        )
        # Find surrounding parcels with potatoes:
        parcel_index = self._parcel_finder_engine.find_nearest_parcel(
            latitude, longitude
        )
        surrounding_parcels = self._parcel_finder_engine.get_surrounding_parcels(
            parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
        )

        # Overlap metrics for surrounding parcels:
        potato_area_in_radius, potato_area_ratio = (
            self._parcel_finder_engine.determine_overlap_in_radius(
                parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
            )
        )
        self._logger.info(
            "Total potato area within %s meters: %s m2 (%.2f%% of the area)",
            radius,
            potato_area_in_radius,
            potato_area_ratio * 100,
        )

        # Find the emergence date of the Colorado Beetle for the given location:
        emergence_date = self._coloradobeetle_engine.calculate_historic_emergence(
            self._parcel_finder_engine.get_parcel_geometry_by_index(parcel_index),
            year=year,
        )
        return HistoricEmergence(
            emergence_date=emergence_date, surrounding_parcels=surrounding_parcels
        )

    def _get_future_emergence(
        self,
        latitude: float,
        longitude: float,
        radius: int = 1000,
    ) -> Emergence:
        """Handler for the GET /api/v1/{species}/emergence endpoint.
        Returns:
            Emergence: A data model containing the emergence date and surrounding parcels.
        """
        logging.info(
            "Received request for future emergence date at location (%s, %s)",
            latitude,
            longitude,
        )
        # Find surrounding parcels with potatoes:
        parcel_index = self._parcel_finder_engine.find_nearest_parcel(
            latitude, longitude
        )
        surrounding_parcels = self._parcel_finder_engine.get_surrounding_parcels(
            parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
        )
        self._logger.info(
            "Found %s surrounding parcels with potatoes within %s meters",
            len(surrounding_parcels),
            radius,
        )

        # Overlap metrics for surrounding parcels:
        potato_area_in_radius, potato_area_ratio = (
            self._parcel_finder_engine.determine_overlap_in_radius(
                parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
            )
        )
        self._logger.info(
            "Total potato area within %s meters: %s m2 (%.2f%% of the area)",
            radius,
            potato_area_in_radius,
            potato_area_ratio * 100,
        )

        # Find the emergence date of the Colorado Beetle for the given location:
        parcel_geometry = self._parcel_finder_engine.get_parcel_geometry_by_index(
            parcel_index
        )
        lon, lat = self._coloradobeetle_engine.get_centroid_coordinates(parcel_geometry)
        emergence_information = self._coloradobeetle_engine.calculate_future_emergence(
            lat, lon
        )

        # Build GeoJSON for the surrounding parcels:
        geojson = self._parcel_finder_engine.build_colored_geojson(
            parcel_index, {"GEWASGROEP": "Aardappelen"}, radius=radius
        )

        feature_count = len(geojson.get("features", [])) if geojson else 0
        self._logger.info("GeoJSON feature count: %s", feature_count)

        # Return the emergence data along with surrounding parcel information and GeoJSON for visualization
        return Emergence(
            adult_emergence_date=emergence_information.adult_emergence,
            larvae_emergence_date=emergence_information.larvae_emergence,
            potato_area_last_season_ha=potato_area_in_radius
            / 10000,  # Convert m2 to ha
            potato_area_ratio_last_season=potato_area_ratio,
            surrounding_parcels=surrounding_parcels,
            geojson=geojson,
        )

    def _get_detection_count_heatmap_geojson(
        self, start_date: str, end_date: str
    ) -> FileResponse:
        """Generate and return a GeoJSON heatmap of detection counts."""
        detections = self._gbif_api.get_detections(
            species_key=1047536,  # Colorado Beetle species key
            start_date=start_date,
            end_date=end_date,
            limit=250,
            country=CountryCode.BELGIUM,
        )
        geo_dataframe = self._emerge_mapper.add_heatmap_column(
            [(det.decimal_latitude, det.decimal_longitude) for det in detections],
            column_name="heatmap",
        )
        self._logger.info(
            (
                "Generating detection-count GeoJSON for detections between %s and %s."
                " Number of detections: %s",
            ),
            start_date,
            end_date,
            len(detections),
        )

        file_name = f"gbif_detection_counts_{start_date}_{end_date}.geojson"
        _, output_path = tempfile.mkstemp(
            prefix="gbif_detection_counts_",
            suffix=".geojson",
            dir=tempfile.gettempdir(),
        )

        geojson_data = json.loads(geo_dataframe.to_json())
        with open(output_path, "w", encoding="utf-8") as geojson_file:
            json.dump(geojson_data, geojson_file)

        self._logger.info(
            "Wrote temporary GBIF detection-count GeoJSON to %s", output_path
        )
        return FileResponse(
            path=output_path,
            media_type="application/geo+json",
            filename=file_name,
            background=BackgroundTask(self._remove_temp_file, output_path),
        )

    def _get_emergence_prediction_heatmap_geojson(
        self,
        year: int,
    ) -> FileResponse | None:
        """Generate and return a GeoJSON file of emergence predictions for each region."""
        spatial_units = self._build_emergence_prediction_region_dates()

        _, output_path = tempfile.mkstemp(
            prefix=f"emergence_predictions_{year}_",
            suffix=".geojson",
            dir=tempfile.gettempdir(),
        )

        geojson_data = json.loads(spatial_units.to_json(default=str))
        with open(output_path, "w", encoding="utf-8") as geojson_file:
            json.dump(geojson_data, geojson_file)

        self._logger.info("Wrote emergence prediction GeoJSON to %s", output_path)
        return FileResponse(
            path=output_path,
            media_type="application/geo+json",
            filename=f"emergence_prediction_heatmap_{year}.geojson",
            background=BackgroundTask(self._remove_temp_file, output_path),
        )

    def _get_first_detection_heatmap_geojson(
        self, year: int, start_date: str = "", end_date: str = "", life_stage: str = ""
    ) -> FileResponse | None:
        """Generate and return a GeoJSON heatmap with the first detection date per region.
        Args:
            year (int): The year for which to generate the heatmap.
            start_date (str): The start date to filter detections.
            end_date (str): The end date to filter detections.
            life_stage (str): The life stage to filter detections (e.g., "larva" or "adult").
        Returns:
            FileResponse: A response containing the generated GeoJSON file.
        """
        spatial_units = self._build_detection_region_dates(
            year=year, start_date=start_date, end_date=end_date, life_stage=life_stage
        )

        _, output_path = tempfile.mkstemp(
            prefix=f"first_detection_heatmap_{year}_",
            suffix=".geojson",
            dir=tempfile.gettempdir(),
        )

        geojson_data = json.loads(spatial_units.to_json(default=str))
        with open(output_path, "w", encoding="utf-8") as geojson_file:
            json.dump(geojson_data, geojson_file)

        self._logger.info("Wrote first detection heatmap GeoJSON to %s", output_path)
        return FileResponse(
            path=output_path,
            media_type="application/geo+json",
            filename=f"first_detection_heatmap_{year}.geojson",
            background=BackgroundTask(self._remove_temp_file, output_path),
        )

    def _build_detection_region_dates(
        self, year: int, start_date: str = "", end_date: str = "", life_stage: str = ""
    ):
        """Populate spatial units with first observed detection date for each region.
        Args:
            year (int): The year for which to build the detection dates.
            start_date (str): The start date to filter detections.
            end_date (str): The end date to filter detections.
            life_stage (str): The life stage to filter detections (e.g., "larva" or "adult").
        Returns:
            GeoDataFrame: A GeoDataFrame containing spatial units with first detection dates.
        """
        detections = self._gbif_api.get_detections(
            species_key=1047536,  # Colorado Beetle species key
            start_date=start_date or f"{year}-01-01",
            end_date=end_date or f"{year}-12-31",
            limit=250,
            country=CountryCode.BELGIUM,
            life_stage=life_stage,
        )

        self._logger.info(
            "Building first-detection heatmap for year %s with %s detections",
            year,
            len(detections),
        )
        return self._emerge_mapper.add_first_detection_date_column(
            detections=detections,
            column_name="first_detection_date",
        )

    def _build_emergence_prediction_region_dates(self):
        """Populate spatial units with emergence prediction dates for each region."""
        spatial_units = deepcopy(self._emerge_mapper.get_spatial_units())
        spatial_units["adult_emergence_date"] = None
        spatial_units["larvae_emergence_date"] = None

        for unit_index, unit in spatial_units.iterrows():
            lat, lon = float(unit["CENTER_LAT"]), float(unit["CENTER_LON"])
            self._logger.info(
                "Calculating future emergence for spatial unit at centroid (%s, %s)",
                lat,
                lon,
            )
            emergence_information = (
                self._coloradobeetle_engine.calculate_future_emergence(lat, lon)
            )
            spatial_units.at[unit_index, "adult_emergence_date"] = (
                emergence_information.adult_emergence
            )
            spatial_units.at[unit_index, "larvae_emergence_date"] = (
                emergence_information.larvae_emergence
            )

        return spatial_units

    def _get_potato_fields_heatmap_tiff(
        self,
        resolution_deg: float = 0.001,
        smooth_sigma_pixels: float = 1.5,
        supersample_factor: float = 2.0,
    ) -> FileResponse:
        """Generate and return a GeoTIFF heatmap of potato fields in Flanders.
        Args:
            resolution_deg (float): The resolution of the output heatmap in degrees.
            smooth_sigma_pixels (float): The sigma for Gaussian smoothing in pixels.
            supersample_factor (float): The factor by which to supersample the heatmap for better smoothing.
        Returns:
            FileResponse: A response containing the generated GeoTIFF file.
        """
        self._logger.info(
            "Generating potato heatmap TIFF at resolution %.6f (sigma=%.2f, supersample=%.2f)",
            resolution_deg,
            smooth_sigma_pixels,
            supersample_factor,
        )
        heatmap_path = self._parcel_finder_engine.generate_potato_heatmap_tiff(
            resolution_deg=resolution_deg,
            parcel_filter={"GEWASGROEP": "Aardappelen"},
            smooth_sigma_pixels=smooth_sigma_pixels,
            supersample_factor=supersample_factor,
        )
        file_name = f"flanders_potato_heatmap_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.tiff"
        return FileResponse(
            path=heatmap_path,
            media_type="image/tiff",
            filename=file_name,
        )

    def _get_detection_timeseries_graph(
        self,
        start_date: str,
        end_date: str,
        aggregate_days: int = 1,
        life_stage: str = "",
        use_regions: bool = True,
        split_life_stages: bool = False,
    ) -> FileResponse:
        """Generate and return a detection graph for the specified date range."""
        self._logger.info(
            "Generating detection timeseries graph for detections between %s and %s (aggregate_days=%s, use_regions=%s, split_life_stages=%s).",
            start_date,
            end_date,
            aggregate_days,
            use_regions,
            split_life_stages,
        )
        detections = self._gbif_api.get_detections(
            species_key=1047536,  # Colorado Beetle species key
            start_date=start_date,
            end_date=end_date,
            limit=250,
            country=CountryCode.BELGIUM,
            life_stage=life_stage,
        )
        graph_path = self._emerge_mapper.generate_detection_timeseries_graph(
            detections=detections,
            start_date=start_date,
            end_date=end_date,
            aggregate_days=aggregate_days,
            use_regions=use_regions,
            split_life_stages=split_life_stages,
        )
        file_name = f"detection_timeseries_{start_date}_{end_date}.png"
        return FileResponse(
            path=graph_path,
            media_type="image/png",
            filename=file_name,
            background=BackgroundTask(self._remove_temp_file, graph_path),
        )

    def _get_emergence_conditions_timeseries_graph(
        self,
        latitude: float,
        longitude: float,
    ) -> FileResponse:
        """Generate a timeseries graph with soil temperature, GDD, and thresholds."""
        self._logger.info(
            "Generating emergence conditions timeseries graph for (%s, %s)",
            latitude,
            longitude,
        )
        graph_path = (
            self._coloradobeetle_engine.generate_emergence_conditions_timeseries_graph(
                lat=latitude,
                lon=longitude,
            )
        )
        file_name = f"emergence_conditions_timeseries_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.png"
        return FileResponse(
            path=graph_path,
            media_type="image/png",
            filename=file_name,
            background=BackgroundTask(self._remove_temp_file, graph_path),
        )


def main(
    service_account_json: str,
    service_account_email: str,
    parcels_file: str,
    flanders_mask_path: str,
    emergence_shapefile_path: str,
):
    """Main function to authenticate and initialize Earth Engine.
    Args:
        service_account_json (str): Path to the service account JSON key file.
        service_account_email (str): Email of the service account.
        parcels_file (str): Path to the parcels shapefile.
    """
    # Initialise the Colorado Beetle Engine with Earth Engine credentials
    colorado_beetle_engine = ColoradoBeetleEngine(
        gee_service_account_email=service_account_email,
        gee_service_account_json=service_account_json,
    )
    colorado_beetle_engine.connect()

    # Load parcel engine:
    parcel_finder = ParcelFinderEngine(parcels_file, flanders_mask_path)

    # Initialize the Emergence Mapper with the administrative units shapefile
    emergence_mapper = EmergenceMapper(emergence_shapefile_path)

    # Create API:
    prediction_api = PredictionApi(
        title="OpenAgri Prediction API",
        welcome_message="Welcome to the OpenAgri Prediction API!",
        api_keys={"testkey123": "Test User"},
        coloradobeetle_engine=colorado_beetle_engine,
        parcel_finder_engine=parcel_finder,
        emergence_mapper=emergence_mapper,
        gbif_api=GbifApi(base_url="https://api.gbif.org/v1"),
    )
    prediction_api.register_endpoints()

    logging.info("Starting the Prediction API server...")
    prediction_api.start()


if __name__ == "__main__":
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    gee_serviceaccount_json = os.getenv("GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON")
    gee_serviceaccount_email = os.getenv("GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL")
    parcels_file_2024 = os.getenv("PARCELS_FILE", "parcels_2024.shp")
    flanders_mask_file_path = os.getenv("FLANDERS_MASK_FILE", "flanders_mask.shp")
    SPATIAL_UNIT_SHAPEFILE_path = os.getenv("SPATIAL_UNIT_SHAPEFILE", "")
    if not gee_serviceaccount_json or not gee_serviceaccount_email:
        raise ValueError(
            (
                "Missing Google Earth Engine credentials.",
                "Please set the following environment variables:",
                "GOOGLE_EARTH_ENGINE_CREDENTIALS_JSON and GOOGLE_EARTH_ENGINE_CREDENTIALS_EMAIL.",
            )
        )
    main(
        gee_serviceaccount_json,
        gee_serviceaccount_email,
        parcels_file_2024,
        flanders_mask_file_path,
        SPATIAL_UNIT_SHAPEFILE_path,
    )
