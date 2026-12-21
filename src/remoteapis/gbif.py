"""API access to GBIF (Global Biodiversity Information Facility) data."""

from dataclasses import dataclass, fields
from enum import Enum
from typing import Any
import re
import requests


@dataclass
class Detection:
    """Dataclass representing a detection of a species."""

    key: int
    species_key: int
    country: str
    event_date: str
    decimal_latitude: float
    decimal_longitude: float
    life_stage: str = "unknown"


class CountryCode(Enum):
    """Enumeration for country codes."""

    BELGIUM = "BE"
    NETHERLANDS = "NL"


class GbifApi:
    """Client for accessing GBIF API data."""

    def __init__(self, base_url: str = "https://api.gbif.org/v1"):
        self._base_url = base_url
        self._timeout = 10

    def _get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict:
        """Make a GET request to the GBIF API."""
        url = f"{self._base_url}/{endpoint}"
        print(f"Requesting URL: {url} with params: {params}")
        response = requests.get(url, params=params, timeout=self._timeout)
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _to_snake_case(value: str) -> str:
        """Convert mixed or camelCase keys to snake_case.
        Params:
            value (str): The string to convert.
        Returns:
            str: The converted snake_case string.
        """
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()
        return snake.replace("-", "_").replace(" ", "_")

    def get_species(self, species_key: int) -> dict:
        """Get species information by species key.
        Params:
            species_key (int): The key of the species to retrieve.
        Returns:
            dict: A dictionary containing species information.
        """
        endpoint = f"species/{species_key}"
        return self._get(endpoint)

    def get_detections(
        self,
        species_key: int,
        country: CountryCode | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        life_stage: str = "",
        limit: int = 10,
    ) -> list[Detection]:
        """Get detections of a species by species key and country.
        Params:
            species_key (int): The key of the species to retrieve detections for.
            country (CountryCode): The country code to filter detections.
            start_date (str): The start date to filter detections.
            end_date (str): The end date to filter detections.
            limit (int): The maximum number of detections to retrieve.
        Returns:
            list[Detection]: A list of Detection objects.
        """
        endpoint = "occurrence/search"  # GBIF API endpoint for detections
        params = {"taxonKey": species_key, "limit": limit}
        if country:
            params["country"] = country.value
        if start_date:
            params["eventDate"] = f"{start_date},{end_date}" if end_date else start_date
        if life_stage:
            params["lifeStage"] = life_stage
        occurrence_fields = {field.name for field in fields(Detection)}
        results = []

        offset = 0
        end_of_records = False
        while not end_of_records:
            params["offset"] = offset
            occurrences_page = self._get(endpoint, params=params)
            end_of_records = occurrences_page.get("endOfRecords", True)
            for occurrence in occurrences_page.get("results", []):
                try:
                    filtered_data = {
                        self._to_snake_case(k): v
                        for k, v in occurrence.items()
                        if self._to_snake_case(k) in occurrence_fields
                    }
                    results.append(Detection(**filtered_data))
                except (TypeError, ValueError) as ex:
                    print(ex)
                    continue
            offset += params["limit"]
        return results


if __name__ == "__main__":
    gbif_api = GbifApi()
    species_info = gbif_api.get_species(1047536)
    detections = gbif_api.get_detections(
        1047536,
        country=CountryCode.BELGIUM,
        limit=250,
        start_date="2026-01-01",
        end_date="2026-12-31",
    )
