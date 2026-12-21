"""Colorado Beetle Engine for predicting emergence dates based on soil temperature and GDD."""

# Standard library imports
import datetime
import logging
import tempfile

# Third-party imports
from dataclasses import dataclass
import ee
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

# Local imports
from remoteapis.rmi import RmiApi
from remoteapis.openmeteo import OpenMeteoApi, SoilDepth, SoilDepthDailyMean
from engines.parcels import ParcelGeometry


@dataclass
class CbEmergenceBaseData:
    """Dataclass to hold base data for Colorado Beetle emergence calculation."""

    lat: float
    lon: float
    soil_temperature_data: pd.DataFrame
    gdd_data: pd.DataFrame
    adult_emergence: str
    larvae_emergence: str


class ColoradoBeetleEngine:
    """Engine to calculate Colorado Beetle emergence dates based on soil temperature and GDD."""

    def __init__(
        self,
        gee_service_account_email,
        gee_service_account_json,
        soil_threshold_c: float = 12.50,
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
        self._logger.info(
            "Initializing Colorado Beetle Engine with soil threshold: %s°C, base temp: %s°C, target GDD: %s",
            soil_threshold_c,
            base_temp_c,
            target_gdd,
        )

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
        self._logger.info("Authenticating and initializing Earth Engine...")
        ee.Initialize(self._credentials)
        self._logger.info("Earth Engine authenticated & initialized.")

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

        mean_temp = ee.Algorithms.If(mean_temp, mean_temp, -9999)

        return img.set(
            {"mean_temp_K": mean_temp, "date": img.date().format("YYYY-MM-dd")}
        )

    def _get_centroid(self, parcel_geometry: ParcelGeometry) -> ee.Geometry:
        """Get the centroid of the parcel geometry as an Earth Engine Point.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel.
        Returns:
            ee.Geometry: The centroid of the parcel geometry as an Earth Engine Point.
        """
        lon, lat = self.get_centroid_coordinates(parcel_geometry)
        return ee.Geometry.Point([lon, lat])

    def get_centroid_coordinates(
        self, parcel_geometry: ParcelGeometry
    ) -> tuple[float, float]:
        """Get centroid coordinates (lon, lat) directly from local parcel geometry.
        Args:
            parcel_geometry (ParcelGeometry): The geometry of the parcel.
        Returns:
            tuple[float, float]: Longitude and latitude of the centroid.
        """
        centroid = parcel_geometry.geometry_wgs.centroid
        return centroid.x, centroid.y

    def calculate_future_emergence(self, lat: float, lon: float) -> CbEmergenceBaseData:
        """Placeholder method to perform Colorado Beetle related calculations.
        Args:
            lat (float): Latitude of the location.
            lon (float): Longitude of the location.
        Returns:
            dict: A dictionary containing predicted emergence dates for adult and larvae stages.
        """
        # Fetch soil temperature forecast data from OpenMeteo API for the next 7 days + the historic dates since beginning of the year:
        self._logger.debug(
            "Calculating future emergence for location (%s, %s)", lat, lon
        )

        now_utc = datetime.datetime.now(datetime.timezone.utc).date()
        start_of_year = datetime.date(now_utc.year, 1, 1)
        recent_window_start = now_utc - datetime.timedelta(days=32)
        recent_past_days = min(32, max(0, (now_utc - start_of_year).days))

        df_soil_temp_recent = self._open_meteo_api.get_soil_temperatures(
            lat,
            lon,
            forecast_days=7,
            past_days=recent_past_days,
            depth=SoilDepth.DEPTH_18CM,
        )

        soil_temperature_parts = [df_soil_temp_recent]
        if recent_window_start > start_of_year:
            df_soil_temp_historic = self._open_meteo_api.get_soil_temperatures_historic(
                lat,
                lon,
                start_date=start_of_year.isoformat(),
                end_date=(recent_window_start - datetime.timedelta(days=1)).isoformat(),
                depth=SoilDepthDailyMean.DEPTH_0_TO_7CM_MEAN,
            )
            soil_temperature_parts.append(df_soil_temp_historic)

        df_soil_temp = (
            pd.concat(soil_temperature_parts, ignore_index=True)
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .reset_index(drop=True)
        )

        df_emergence = df_soil_temp.loc[
            df_soil_temp["soil_temperature"] > self._soil_threshold_c
        ]
        if df_emergence.empty:
            return CbEmergenceBaseData(
                lat=lat,
                lon=lon,
                soil_temperature_data=df_soil_temp,
                gdd_data=pd.DataFrame(),
                adult_emergence="No emergence likely in the next 7 days",
                larvae_emergence="No emergence likely in the next 7 days",
            )

        emergence_date = df_emergence["date"].iloc[0]
        self._logger.info("Emergence likely on %s", emergence_date)

        growing_degree_days = self._open_meteo_api.calculate_growing_degree_days(
            latitude=lat,
            longitude=lon,
            start_date=emergence_date,
            base_temperature=self._base_temp_c,
        )
        larvae_emergence_entry = growing_degree_days.loc[
            growing_degree_days["cumulative_gdd"] >= self._target_gdd
        ]
        if larvae_emergence_entry.empty:
            return CbEmergenceBaseData(
                lat=lat,
                lon=lon,
                soil_temperature_data=df_soil_temp,
                gdd_data=growing_degree_days,
                adult_emergence=emergence_date.date().isoformat(),
                larvae_emergence="Target GDD not reached within forecast period",
            )

        larvae_emergence_date: datetime.datetime = larvae_emergence_entry.iloc[0][
            "date"
        ]
        self._logger.debug(
            "Larvae emergence likely on %s based on GDD", larvae_emergence_date
        )
        self._logger.info(
            "%s,%s",
            emergence_date.date().isoformat(),
            larvae_emergence_date.date().isoformat(),
        )
        return CbEmergenceBaseData(
            lat=lat,
            lon=lon,
            soil_temperature_data=df_soil_temp,
            gdd_data=growing_degree_days,
            adult_emergence=emergence_date.date().isoformat(),
            larvae_emergence=larvae_emergence_date.date().isoformat(),
        )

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
        # Use local geometry for coordinates and EE geometry for EE filtering.
        lon, lat = self.get_centroid_coordinates(parcel_geometry)
        centroid = self._get_centroid(parcel_geometry)
        start_date = ee.Date.fromYMD(year, 1, 1)
        end_date = ee.Date.fromYMD(year, 12, 31)

        # ERA5 LAND DAILY
        era5 = (
            ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
            .filterDate(start_date, end_date)
            .filterBounds(centroid)
        )

        self._logger.debug(
            "Processing ERA5 data for year %s and location (%s, %s)", year, lat, lon
        )
        era5_with_mean = era5.map(lambda img: self._process_soil_temp(img, centroid))

        # Find first date where soil temp >= threshold
        self._logger.debug(
            "Finding emergence date based on soil temperature threshold of %s°C",
            self._soil_threshold_c,
        )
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
        self._logger.debug(
            "Emergence date based on soil temperature: %s", emergence_date_str
        )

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
        self._logger.debug(
            "Calculating GDD from emergence date %s using RMI API [%s, %s]",
            gdd_start_dt.date(),
            lat,
            lon,
        )
        nearest_weather_station = self.rmi_api.get_nearest_station(lat=lat, lon=lon)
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

    def generate_emergence_conditions_timeseries_graph(
        self,
        lat: float,
        lon: float,
    ) -> str:
        """Generate a timeseries graph with soil temperature (Y1), GDD (Y2), and thresholds.
        Params:
            lat: Latitude of the location.
            lon: Longitude of the location.
        Returns:
            Path to the generated PNG image.
        """
        _emergence_information = self.calculate_future_emergence(lat, lon)
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        year_start_ts = pd.Timestamp(datetime.date(now_utc.year, 1, 1), tz="UTC")

        soil_df = _emergence_information.soil_temperature_data.copy()
        soil_df["date"] = pd.to_datetime(soil_df["date"], errors="coerce", utc=True)
        soil_df = soil_df.dropna(subset=["date", "soil_temperature"])
        if soil_df.empty:
            raise ValueError("No soil temperature data available to generate graph")

        soil_daily = (
            soil_df.assign(date=soil_df["date"].dt.floor("D"))
            .groupby("date", as_index=False)
            .agg(soil_temperature=("soil_temperature", "mean"))
        )
        soil_daily = soil_daily.sort_values(by="date")

        gdd_daily = _emergence_information.gdd_data.copy()
        if not gdd_daily.empty:
            gdd_daily["date"] = pd.to_datetime(
                gdd_daily["date"], errors="coerce", utc=True
            )
            gdd_daily = gdd_daily.dropna(subset=["date", "cumulative_gdd"])
            gdd_daily = gdd_daily.sort_values(by="date")

        soil_threshold_rows = soil_daily[
            soil_daily["soil_temperature"] >= self._soil_threshold_c
        ]
        soil_threshold_point = (
            soil_threshold_rows.iloc[0] if not soil_threshold_rows.empty else None
        )

        gdd_threshold_rows = gdd_daily[gdd_daily["cumulative_gdd"] >= self._target_gdd]
        gdd_threshold_point = (
            gdd_threshold_rows.iloc[0] if not gdd_threshold_rows.empty else None
        )

        max_available_date = max(
            soil_daily["date"].max(),
            gdd_daily["date"].max(),
        )
        window_end = max_available_date
        if gdd_threshold_point is not None:
            window_end = gdd_threshold_point["date"] + pd.Timedelta(days=14)

        soil_plot = soil_daily[
            (soil_daily["date"] >= year_start_ts) & (soil_daily["date"] <= window_end)
        ]
        gdd_plot = gdd_daily[
            (gdd_daily["date"] >= year_start_ts) & (gdd_daily["date"] <= window_end)
        ]

        fig, ax1 = plt.subplots(figsize=(16, 8))
        ax2 = ax1.twinx()

        ax1.plot(
            soil_plot["date"],
            soil_plot["soil_temperature"],
            color="#2C7FB8",
            linewidth=2.0,
            label="Soil Temperature (C)",
        )
        ax1.axhline(
            self._soil_threshold_c,
            color="#E67E22",
            linestyle="--",
            linewidth=1.5,
            label=f"Soil Threshold ({self._soil_threshold_c:.1f}C)",
        )

        if not gdd_plot.empty:
            ax2.plot(
                gdd_plot["date"],
                gdd_plot["cumulative_gdd"],
                color="#8E44AD",
                linewidth=2.0,
                label="Cumulative GDD",
            )
        ax2.axhline(
            self._target_gdd,
            color="#C0392B",
            linestyle="-.",
            linewidth=1.5,
            label=f"Target GDD ({self._target_gdd:.0f})",
        )

        ax1.set_title("Soil Temperature and Growing Degree Days")
        ax1.set_xlabel("Date")
        ax1.set_ylabel("Soil Temperature (C)")
        ax2.set_ylabel("Cumulative GDD")
        ax1.set_xlim(
            mdates.date2num(year_start_ts.to_pydatetime()),
            mdates.date2num(window_end.to_pydatetime()),
        )
        ax1.grid(alpha=0.3)
        ax1.tick_params(axis="x", rotation=45)

        if (
            soil_threshold_point is not None
            and soil_threshold_point["date"] <= window_end
        ):
            ax1.scatter(
                [soil_threshold_point["date"]],
                [soil_threshold_point["soil_temperature"]],
                color="#E67E22",
                zorder=5,
            )
            ax1.annotate(
                (
                    "Soil threshold met\n"
                    f"{soil_threshold_point['date'].date().isoformat()}"
                ),
                xy=(
                    soil_threshold_point["date"],
                    soil_threshold_point["soil_temperature"],
                ),
                xytext=(10, 15),
                textcoords="offset points",
                fontsize=9,
                arrowprops={"arrowstyle": "->", "color": "#E67E22"},
            )

        if (
            gdd_threshold_point is not None
            and gdd_threshold_point["date"] <= window_end
        ):
            ax2.scatter(
                [gdd_threshold_point["date"]],
                [gdd_threshold_point["cumulative_gdd"]],
                color="#C0392B",
                zorder=5,
            )
            ax2.annotate(
                (
                    "GDD threshold met\n"
                    f"{gdd_threshold_point['date'].date().isoformat()}"
                ),
                xy=(gdd_threshold_point["date"], gdd_threshold_point["cumulative_gdd"]),
                xytext=(10, -20),
                textcoords="offset points",
                fontsize=9,
                arrowprops={"arrowstyle": "->", "color": "#C0392B"},
            )

        lines_1, labels_1 = ax1.get_legend_handles_labels()
        lines_2, labels_2 = ax2.get_legend_handles_labels()
        ax1.legend(lines_1 + lines_2, labels_1 + labels_2, loc="upper left")

        fig.tight_layout()
        _, output_path = tempfile.mkstemp(
            prefix="emergence_conditions_timeseries_",
            suffix=".png",
            dir=tempfile.gettempdir(),
        )
        fig.savefig(output_path, dpi=150, bbox_inches="tight")
        plt.close(fig)

        return output_path
