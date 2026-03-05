"""Colorado Beetle Engine for predicting emergence dates based on soil temperature and GDD."""

# Standard library imports
import datetime
import logging

# Third-party imports
import ee

# Local imports
from remoteapis.rmi import RmiApi
from remoteapis.openmeteo import OpenMeteoApi, SoilDepth
from engines.parcels import ParcelGeometry


class ColoradoBeetleEngine:
    """Engine to calculate Colorado Beetle emergence dates based on soil temperature and GDD."""

    def __init__(
        self,
        gee_service_account_email,
        gee_service_account_json,
        soil_threshold_c: float = 290.15,
        base_temp_c: float = 11.0,
        target_gdd: float = 100.0,
    ):
        """Initialize the ColoradoBeetleEngine with Earth Engine credentials.
        Args:
            gee_service_account_email (str): Email of the Google Earth Engine service account.
            gee_service_account_json (str): Path to the JSON key file for the service account.
            soil_threshold_c (float): Soil temperature threshold in Celsius for emergence calculation.
            base_temp_c (float): Base temperature in Celsius for GDD calculation.
            target_gdd (float): Target Growing Degree Days for emergence prediction.
        """
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)

        # Authenticate and initialize Earth Engine
        self._credentials = ee.ServiceAccountCredentials(
            gee_service_account_email, gee_service_account_json
        )

        # Create API helpers:
        self.rmi_api = RmiApi()
        self._open_meteo_api = OpenMeteoApi()
        self._soil_threshold_c = soil_threshold_c
        self._soil_threshold_k = soil_threshold_c + 273.15
        self._base_temp_c = base_temp_c
        self._target_gdd = target_gdd

    def connect(self):
        """Authenticate and initialize Earth Engine."""
        ee.Initialize(self._credentials)
        self._logger.debug("Earth Engine authenticated & initialized.")

    def _process_soil_temp(self, img: ee.Image, location: ee.Geometry) -> ee.Element:
        """Process a single ERA5 image to extract mean soil temperature for the AOI.
        Args:
            img (ee.Image): An image from the ERA5 LAND DAILY_AGGR collection.
            location (ee.Geometry): The location for which to extract the mean soil temperature.
        Returns:
            ee.Element: The input image with an added property 'mean_temp_K' containing the mean soil temperature in Kelvin.
        """
        # extract pixel value (first() = single pixel)
        mean_temp = (
            img.select("soil_temperature_level_1")
            .reduceRegion(
                reducer=ee.Reducer.first(), geometry=location, scale=9000, maxPixels=1e6
            )
            .get("soil_temperature_level_1")
        )
        self._logger.info("Available bands: %s", img.bandNames().getInfo())
        self._logger.info("Extracted mean_temp: %s", mean_temp.getInfo())

        mean_temp = ee.Algorithms.If(mean_temp, mean_temp, -9999)

        return img.set(
            {"mean_temp_K": mean_temp, "date": img.date().format("YYYY-MM-dd")}
        )

    def _get_centroid(self, parcel_geometry: ParcelGeometry) -> ee.Geometry.Point:
        """Get the centroid of the parcel geometry as an Earth Engine Point.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel.
        Returns:
            ee.Geometry.Point: The centroid of the parcel geometry as an Earth Engine Point.
        """
        centroid = parcel_geometry.geometry_wgs.centroid
        lon = centroid.x
        lat = centroid.y
        return ee.Geometry.Point([lon, lat])

    def calculate_future_emergence(self, parcel_geometry: ParcelGeometry) -> str:
        """Placeholder method to perform Colorado Beetle related calculations.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel.
        Returns:
            str: A string representing the emergence date or a message if not found.
        """
        # Earth Engine geometry for extraction
        centroid = self._get_centroid(parcel_geometry)
        lon, lat = centroid.coordinates().getInfo()
        df_soil_temp = self._open_meteo_api.get_daily_soil_temperatures(
            lat,
            lon,
            forecast_days=7,
            depth=SoilDepth.DEPTH_18CM,
        )
        df_emergence = df_soil_temp.loc[
            df_soil_temp["soil_temperature"] > self._soil_threshold_c
        ]
        if df_emergence.empty:
            return "No emergence likely in the next 7 days"

        emergence_date = df_emergence["date"].iloc[0]
        self._logger.info("Emergence likely on %s", emergence_date)

        growing_degree_days = self._open_meteo_api.calculate_growing_degree_days(
            latitude=lat,
            longitude=lon,
            start_date=emergence_date,
            base_temperature=self._base_temp_c,
        )
        self._logger.info("Growing degree days: %s", growing_degree_days)
        emergence_date = growing_degree_days.loc[
            growing_degree_days["acc_gdd_C"] >= self._target_gdd
        ]
        if emergence_date.empty:
            return "Target GDD not reached within forecast period"

        return emergence_date.index[0].date().isoformat()

    def calculate_historic_emergence(
        self, parcel_geometry: ParcelGeometry, year: int
    ) -> str:
        """Placeholder method to perform Colorado Beetle related calculations.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel.
            year (int): The year for which to perform the calculation.
        Returns:
            str: A string representing the emergence date or a message if not found.
        """
        # Earth Engine geometry for extraction
        centroid = self._get_centroid(parcel_geometry)
        start_date = ee.Date.fromYMD(year, 1, 1)
        end_date = ee.Date.fromYMD(year, 12, 31)

        # ERA5 LAND DAILY
        era5 = (
            ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
            .filterDate(start_date, end_date)
            .filterBounds(centroid)
        )

        era5_with_mean = era5.map(lambda img: self._process_soil_temp(img, centroid))

        # Find first date where soil temp >= threshold
        emergence_start = (
            era5_with_mean.filter(ee.Filter.gt("mean_temp_K", -9999))
            .filter(ee.Filter.gte("mean_temp_K", self._soil_threshold_k))
            .first()
        )
        emergence_date = ee.Algorithms.If(
            emergence_start,
            ee.Date(emergence_start.get("system:time_start")).format("YYYY-MM-dd"),
            f"No emergence found in {year}",
        )

        emergence_date_str = ee.String(emergence_date).getInfo()
        if not emergence_date_str:
            raise RuntimeError("Failed to retrieve emergence date from Earth Engine.")

        # Convert string → datetime
        if "No emergence" in emergence_date_str:
            gdd_start_dt = datetime.datetime(year, 1, 1)
        else:
            try:
                gdd_start_dt = datetime.datetime.strptime(
                    emergence_date_str, "%Y-%m-%d"
                )
            except ValueError:
                gdd_start_dt = datetime.datetime(year, 1, 1)

        # Calculate growing degree days (GDD) from emergence date using RMI API:
        nearest_weather_station = self.rmi_api.get_nearest_station(
            lat=centroid.coordinates().get(1), lon=centroid.coordinates().get(0)
        )
        daily_temperatures = self.rmi_api.get_daily_temperatures(
            year=year,
            start_dt=gdd_start_dt,
            weather_station_code=nearest_weather_station["code"],
        )

        daily_temperatures["tavg_C"] = (
            daily_temperatures["tmin_C"] + daily_temperatures["tmax_C"]
        ) / 2.0
        daily_temperatures["gdd_C"] = (
            daily_temperatures["tavg_C"] - self._base_temp_c
        ).clip(lower=0)
        daily_temperatures["acc_gdd_C"] = daily_temperatures["gdd_C"].cumsum()
        reached = daily_temperatures[
            daily_temperatures["acc_gdd_C"] >= self._target_gdd
        ]

        if not reached.empty:
            target_date = reached.index[0].date().isoformat()
        else:
            target_date = "Not reached"

        return target_date
