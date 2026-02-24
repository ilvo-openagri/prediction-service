# Standard library imports
from datetime import datetime
from urllib.parse import quote_plus
import logging
import math

# Third-party imports
import pandas as pd
import requests


class RmiApi:
    """Client for RMI synoptic station lookup and temperature retrieval."""

    _BASE_WFS_URL = "https://opendata.meteo.be/service/ows"

    def __init__(self, timeout_seconds: int = 30):
        self._logger = logging.getLogger(__name__)
        self._timeout_seconds = timeout_seconds

    @staticmethod
    def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Compute great-circle distance in kilometers."""
        radius_km = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1))
            * math.cos(math.radians(lat2))
            * math.sin(dlon / 2) ** 2
        )
        return 2 * radius_km * math.asin(math.sqrt(a))

    def _get_json(self, url: str) -> dict:
        response = requests.get(url, timeout=self._timeout_seconds)
        response.raise_for_status()
        return response.json()

    def get_nearest_station(self, lat: float, lon: float) -> dict:
        """Find nearest RMI synoptic station for a coordinate pair."""
        self._logger.debug(
            "Using centroid for RMI station lookup: lat=%s lon=%s", lat, lon
        )

        stations_url = (
            f"{self._BASE_WFS_URL}"
            "?service=wfs&version=2.0.0&request=GetFeature"
            "&typeNames=synop:synop_station&outputformat=json"
        )
        features = self._get_json(stations_url).get("features", [])
        if not features:
            raise RuntimeError("No RMI synoptic stations returned by API")

        nearest_feature = min(
            features,
            key=lambda feature: self._haversine(
                lat,
                lon,
                feature["geometry"]["coordinates"][1],
                feature["geometry"]["coordinates"][0],
            ),
        )

        station_props = nearest_feature.get("properties", {})
        station_code = station_props.get("code")
        if station_code is None:
            raise RuntimeError("Nearest station is missing 'code' property")

        station_name = station_props.get("name", "")
        self._logger.debug(
            "Nearest RMI station: %s (code %s)", station_name, station_code
        )

        return {
            "code": station_code,
            "name": station_name,
            "feature": nearest_feature,
        }

    def get_daily_temperatures(
        self,
        year: int,
        start_dt: datetime,
        weather_station_code: int,
    ) -> pd.DataFrame:
        """Retrieve daily Tmin/Tmax for nearest station and filter from emergence date."""

        start_iso = f"{year}-01-01T00:00:00Z"
        cql = f"code = {weather_station_code} AND timestamp DURING {start_iso}/P1Y"
        cql_encoded = quote_plus(cql)

        data_url = (
            f"{self._BASE_WFS_URL}"
            "?service=wfs&version=2.0.0&request=GetFeature"
            "&typeNames=synop:synop_data"
            "&outputformat=json"
            f"&CQL_FILTER={cql_encoded}"
        )

        data_features = self._get_json(data_url).get("features", [])
        if not data_features:
            raise RuntimeError("No synop data found for station and year")

        rows = []
        for feature in data_features:
            properties = feature.get("properties", {})
            temp = properties.get("temp")
            timestamp = properties.get("timestamp")
            if temp is None or timestamp is None:
                continue
            rows.append({"timestamp": timestamp, "temp_C": temp})

        if not rows:
            raise RuntimeError("No valid temperature values found for station and year")

        df = pd.DataFrame(rows)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp").sort_index()

        daily = pd.DataFrame(
            {
                "tmin_C": df["temp_C"].resample("1D").min(),
                "tmax_C": df["temp_C"].resample("1D").max(),
            }
        ).dropna()

        start_ts = pd.Timestamp(start_dt)
        if start_ts.tzinfo is None:
            start_ts = start_ts.tz_localize("UTC")
        else:
            start_ts = start_ts.tz_convert("UTC")

        daily = daily[daily.index >= start_ts]
        return daily
