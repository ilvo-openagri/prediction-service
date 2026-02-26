"""Colorado Beetle Engine for predicting emergence dates based on soil temperature and GDD."""

# Standard library imports
import datetime
import logging

# Third-party imports
import ee

# Local imports
from remoteapis.rmi import RmiApi
from engines.parcels import ParcelGeometry


class ColoradoBeetleEngine:
    """Engine to calculate Colorado Beetle emergence dates based on soil temperature and GDD."""

    def __init__(
        self,
        gee_service_account_email,
        gee_service_account_json,
        soil_threshold: float = 290.15,
        base_temp_c: float = 11.0,
        target_gdd: float = 100.0,
    ):
        """Initialize the ColoradoBeetleEngine with Earth Engine credentials.
        Args:
            gee_service_account_email (str): Email of the Google Earth Engine service account.
            gee_service_account_json (str): Path to the JSON key file for the service account.
            soil_threshold (float): Soil temperature threshold in Kelvin for emergence calculation.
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
        self._soil_threshold = soil_threshold
        self._base_temp_c = base_temp_c
        self._target_gdd = target_gdd

    def connect(self):
        """Authenticate and initialize Earth Engine."""
        ee.Initialize(self._credentials)
        self._logger.debug("Earth Engine authenticated & initialized.")

    def process_soil_temp(self, img: ee.Image, location: ee.Geometry) -> ee.Element:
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

        mean_temp = ee.Algorithms.If(mean_temp, mean_temp, -9999)

        return img.set(
            {"mean_temp_K": mean_temp, "date": img.date().format("YYYY-MM-dd")}
        )

    def calculate_historic_emergence(
        self, parcel_geometry: ParcelGeometry, year: int
    ) -> str:
        """Placeholder method to perform Colorado Beetle related calculations.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel for which to perform the calculation.
            year (int): The year for which to perform the calculation.
        Returns:
            str: A string representing the emergence date or a message if not found.
        """
        # Earth Engine geometry for extraction
        centroid = parcel_geometry.geometry_wgs.centroid
        lon = centroid.x
        lat = centroid.y
        aoi = ee.Geometry.Point([lon, lat])
        start_date = ee.Date.fromYMD(year, 1, 1)
        end_date = ee.Date.fromYMD(year, 12, 31)

        # ERA5 LAND DAILY
        era5 = (
            ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
            .filterDate(start_date, end_date)
            .filterBounds(aoi)
        )

        era5_with_mean = era5.map(lambda img: self.process_soil_temp(img, aoi))

        # Find first date where soil temp >= threshold
        emergence_start = (
            era5_with_mean.filter(ee.Filter.gt("mean_temp_K", -9999))
            .filter(ee.Filter.gte("mean_temp_K", self._soil_threshold))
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
        nearest_weather_station = self.rmi_api.get_nearest_station(lat, lon)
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
