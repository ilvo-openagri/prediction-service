"""Client for fetching weather data from the OpenMeteo API."""

# Standard library imports
import enum

# Third-party imports
from openmeteo_sdk.WeatherApiResponse import WeatherApiResponse
from retry_requests import retry
import openmeteo_requests
import pandas as pd
import requests_cache


class SoilDepth(enum.Enum):
    """Enumeration for soil depth levels."""

    DEPTH_0CM = "soil_temperature_0cm"
    DEPTH_6CM = "soil_temperature_6cm"
    DEPTH_18CM = "soil_temperature_18cm"
    DEPTH_54CM = "soil_temperature_54cm"


class SoilDepthRange(enum.Enum):
    """Enumeration for soil depth ranges."""

    DEPTH_0_TO_7CM = "soil_temperature_0_to_7cm"
    DEPTH_7_TO_28CM = "soil_temperature_7_to_28cm"
    DEPTH_28_TO_100CM = "soil_temperature_28_to_100cm"
    DEPTH_100_TO_255CM = "soil_temperature_100_to_255cm"


class SoilDepthDailyMean(enum.Enum):
    """Enumeration for daily mean soil temperature ranges."""

    DEPTH_0_TO_7CM_MEAN = "soil_temperature_0_to_7cm_mean"
    DEPTH_7_TO_28CM_MEAN = "soil_temperature_7_to_28cm_mean"
    DEPTH_28_TO_100CM_MEAN = "soil_temperature_28_to_100cm_mean"
    DEPTH_100_TO_255CM_MEAN = "soil_temperature_100_to_255cm_mean"


class OpenMeteoApi:
    """Client for fetching weather data from the OpenMeteo API."""

    def __init__(self, past_days: int = 32, forecast_days: int = 16):
        self._cache_session = requests_cache.CachedSession(".cache", expire_after=3600)
        self._retry_session = retry(self._cache_session, retries=5, backoff_factor=0.2)
        self._openmeteo = openmeteo_requests.Client(session=self._retry_session)
        self._past_days = past_days
        self._forecast_days = forecast_days

    def _fetch_data(
        self,
        lat: float,
        lon: float,
        data: list,
        past_days: int | None = None,
        forecast_days: int | None = None,
    ) -> WeatherApiResponse:
        """Fetch temperature forecast data from OpenMeteo API for the given coordinates."""
        requested_past_days = past_days if past_days is not None else self._past_days
        bounded_past_days = min(93, max(0, int(requested_past_days)))
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": data,
            "past_days": bounded_past_days,
            "forecast_days": (
                forecast_days if forecast_days is not None else self._forecast_days
            ),
        }
        responses = self._openmeteo.weather_api(url, params=params)
        return responses[0]

    def _fetch_archive_data(
        self,
        lat: float,
        lon: float,
        data: list,
        start_date: str,
        end_date: str,
        data_granularity: str = "hourly",
    ) -> WeatherApiResponse:
        """Fetch historic weather data from the OpenMeteo historical forecast API."""
        url = "https://historical-forecast-api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
        }
        params[data_granularity] = data
        responses = self._openmeteo.weather_api(url, params=params)
        return responses[0]

    def get_daily_temperatures(
        self,
        lat: float,
        lon: float,
        past_days: int | None = None,
        forecast_days: int | None = None,
    ) -> pd.DataFrame:
        """Get daily temperature data for the given coordinates.
        Params:
            lat: Latitude of the location.
            lon: Longitude of the location.
            past_days: Number of past days to include in the data. If None, uses the default value set in the constructor.
            forecast_days: Number of forecast days to include in the data. If None, uses the default value set in the constructor.
        Returns:
            A pandas DataFrame containing the date and temperature data.
        """
        response = self._fetch_data(
            lat,
            lon,
            data=["temperature_2m"],
            past_days=past_days,
            forecast_days=forecast_days,
        )
        hourly = response.Hourly()
        if hourly is None:
            raise RuntimeError("No hourly data returned by OpenMeteo API")

        hourly_variables = hourly.Variables(0)
        if hourly_variables is None:
            raise RuntimeError("No temperature data returned by OpenMeteo API")
        hourly_temperature_2m = hourly_variables.ValuesAsNumpy()
        hourly_data = {
            "date": pd.date_range(
                start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
                end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
                freq=pd.Timedelta(seconds=hourly.Interval()),
                inclusive="left",
            ),
            "temperature": hourly_temperature_2m,
        }
        return pd.DataFrame(data=hourly_data)

    def get_soil_temperatures(
        self,
        lat: float,
        lon: float,
        past_days: int | None = None,
        forecast_days: int | None = None,
        depth: SoilDepth = SoilDepth.DEPTH_0CM,
    ) -> pd.DataFrame:
        """Get daily soil temperature data for the given coordinates.
        Params:
            lat: Latitude of the location.
            lon: Longitude of the location.
            past_days: Number of past days to include in the data. If None, uses the default value set in the constructor.
            forecast_days: Number of forecast days to include in the data. If None, uses the default value set in the constructor.
        Returns:
            A pandas DataFrame containing the date and soil temperature data.
        """
        response = self._fetch_data(
            lat,
            lon,
            data=[depth.value],
            past_days=past_days,
            forecast_days=forecast_days,
        )
        hourly = response.Hourly()
        if hourly is None:
            raise RuntimeError("No hourly data returned by OpenMeteo API")

        hourly_variables = hourly.Variables(0)
        if hourly_variables is None:
            raise RuntimeError("No soil temperature data returned by OpenMeteo API")
        hourly_soil_temperature = hourly_variables.ValuesAsNumpy()
        hourly_data = {
            "date": pd.date_range(
                start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
                end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
                freq=pd.Timedelta(seconds=hourly.Interval()),
                inclusive="left",
            ),
            "soil_temperature": hourly_soil_temperature,
        }
        return pd.DataFrame(data=hourly_data)

    def get_soil_temperatures_historic(
        self,
        lat: float,
        lon: float,
        start_date: str,
        end_date: str,
        depth: SoilDepthDailyMean = SoilDepthDailyMean.DEPTH_0_TO_7CM_MEAN,
    ) -> pd.DataFrame:
        """Get historic daily mean soil temperature data from the historical forecast API.
        Params:
            lat: Latitude of the location.
            lon: Longitude of the location.
            start_date: Start date in YYYY-MM-DD format.
            end_date: End date in YYYY-MM-DD format.
            depth: Soil depth range daily mean variable.
        Returns:
            A pandas DataFrame containing the date and soil temperature data.
        """
        response = self._fetch_archive_data(
            lat,
            lon,
            data=[depth.value],
            start_date=start_date,
            end_date=end_date,
            data_granularity="daily",
        )
        daily = response.Daily()
        if daily is None:
            raise RuntimeError(
                "No daily data returned by OpenMeteo historical forecast API"
            )

        daily_variables = daily.Variables(0)
        if daily_variables is None:
            raise RuntimeError(
                "No historic daily soil temperature data returned by OpenMeteo historical forecast API"
            )

        daily_soil_temperature = daily_variables.ValuesAsNumpy()
        daily_data = {
            "date": pd.date_range(
                start=pd.to_datetime(daily.Time(), unit="s", utc=True),
                end=pd.to_datetime(daily.TimeEnd(), unit="s", utc=True),
                freq=pd.Timedelta(seconds=daily.Interval()),
                inclusive="left",
            ),
            "soil_temperature": daily_soil_temperature,
        }
        return pd.DataFrame(data=daily_data)

    def get_temperatures_historic(
        self,
        lat: float,
        lon: float,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Get historic hourly air temperature data from the historical forecast API."""
        response = self._fetch_archive_data(
            lat,
            lon,
            data=["temperature_2m"],
            start_date=start_date,
            end_date=end_date,
        )
        hourly = response.Hourly()
        if hourly is None:
            raise RuntimeError(
                "No hourly data returned by OpenMeteo historical forecast API"
            )

        hourly_variables = hourly.Variables(0)
        if hourly_variables is None:
            raise RuntimeError(
                "No historic temperature data returned by OpenMeteo historical forecast API"
            )

        hourly_temperature_2m = hourly_variables.ValuesAsNumpy()
        hourly_data = {
            "date": pd.date_range(
                start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
                end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
                freq=pd.Timedelta(seconds=hourly.Interval()),
                inclusive="left",
            ),
            "temperature": hourly_temperature_2m,
        }
        return pd.DataFrame(data=hourly_data)

    def calculate_growing_degree_days(
        self,
        latitude: float,
        longitude: float,
        start_date,
        base_temperature: float = 10.0,
    ) -> pd.DataFrame:
        """Calculate growing degree days (GDD) from daily temperature data.
        Params:
            start_date: The base date for fetching daily temperature data.
            base_temperature: The base temperature for calculating GDD. Default is 10.0°C.
        Returns:
            A pandas DataFrame containing the date and cumulative GDD.
        """
        start_ts = pd.to_datetime(start_date, utc=True)
        now_ts = pd.Timestamp.now(tz="UTC")
        past_days = (now_ts - start_ts).days

        recent_past_days = min(30, max(0, past_days))
        df_recent = self.get_daily_temperatures(
            latitude,
            longitude,
            past_days=recent_past_days,
            forecast_days=16,
        )

        temperature_parts = [df_recent]
        recent_window_start = (now_ts - pd.Timedelta(days=recent_past_days)).normalize()
        if start_ts.normalize() < recent_window_start:
            df_historic = self.get_temperatures_historic(
                latitude,
                longitude,
                start_date=start_ts.date().isoformat(),
                end_date=(recent_window_start - pd.Timedelta(days=1))
                .date()
                .isoformat(),
            )
            temperature_parts.append(df_historic)

        df = (
            pd.concat(temperature_parts, ignore_index=True)
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
        )
        df = df[df["date"] >= start_ts]

        daily_temperatures = (
            df.assign(date=df["date"].dt.floor("D"))
            .groupby("date", as_index=False)["temperature"]
            .agg(min_temperature="min", max_temperature="max")
        )
        daily_temperatures["mean_temperature"] = (
            daily_temperatures["min_temperature"]
            + daily_temperatures["max_temperature"]
        ) / 2
        daily_temperatures["gdd"] = (
            daily_temperatures["mean_temperature"] - base_temperature
        ).clip(lower=0)
        daily_temperatures["cumulative_gdd"] = daily_temperatures["gdd"].cumsum()
        return daily_temperatures[["date", "cumulative_gdd"]]
