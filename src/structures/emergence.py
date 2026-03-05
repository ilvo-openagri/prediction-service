"""Module to define the HistoricEmergence data model representing historical pest emergence data."""

# Standard library imports
from pydantic import BaseModel

# Local imports
from structures.parcel import Parcel


class HistoricEmergence(BaseModel):
    """Historic emergence model."""

    emergence_date: str
    surrounding_parcels: list[Parcel]


class Emergence(BaseModel):
    """Historic emergence model."""

    emergence_date: str
    surrounding_parcels: list[Parcel]
