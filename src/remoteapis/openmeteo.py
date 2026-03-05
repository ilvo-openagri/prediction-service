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
        past_days: int = None,
        forecast_days: int = None,
    ) -> WeatherApiResponse:
        """Fetch temperature forecast data from OpenMeteo API for the given coordinates."""
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": data,
            "past_days": past_days if past_days is not None else self._past_days,
            "forecast_days": (
                forecast_days if forecast_days is not None else self._forecast_days
            ),
        }
        responses = self._openmeteo.weather_api(url, params=params)
        return responses[0]

    def get_daily_temperatures(
        self, lat: float, lon: float, past_days: int = None, forecast_days: int = None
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

    def get_daily_soil_temperatures(
        self,
        lat: float,
        lon: float,
        past_days: int = None,
        forecast_days: int = None,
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
        past_days = (pd.Timestamp.now(tz="UTC") - pd.to_datetime(start_date)).days
        df = self.get_daily_temperatures(
            latitude, longitude, past_days=max(0, past_days), forecast_days=16
        )
        df = df[df["date"] >= pd.to_datetime(start_date)]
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
