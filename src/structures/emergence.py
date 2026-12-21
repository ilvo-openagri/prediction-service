"""Module to define the HistoricEmergence data model representing historical pest emergence data."""

from typing import Any

from pydantic import BaseModel

# Local imports
from structures.parcel import Parcel


class HistoricEmergence(BaseModel):
    """Historic emergence model."""

    emergence_date: str
    surrounding_parcels: list[Parcel]


class Emergence(BaseModel):
    """Emergence model."""

    adult_emergence_date: str
    larvae_emergence_date: str
    potato_area_last_season_ha: float
    potato_area_ratio_last_season: float
    surrounding_parcels: list[Parcel] | None = None
    geojson: dict[str, Any] | None = None
