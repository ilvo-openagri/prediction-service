"""Module to define the Parcel data classes representing a parcel with geometry and attributes."""

# Standard library imports
from dataclasses import dataclass

# Third-party imports
import pandas as pd
from pydantic import BaseModel
from shapely.geometry.polygon import Polygon


@dataclass
class ParcelGeometry:
    """Data class to represent the geometry of a parcel in both WGS84 and metric systems."""

    geometry_wgs: Polygon
    geometry_metric: Polygon


class Parcel(BaseModel):
    """Data class to represent a parcel with geometry and attributes."""

    oidn: int
    uidn: int
    alvid: int
    hfdtlt: int
    lblhfdtlt: str
    gewasgroep: str
    pm: int
    lblpm: str
    lengte: float
    oppervl: float

    @classmethod
    def from_series(cls, row: "pd.Series") -> "Parcel":
        """Factory method to create a Parcel instance from a pandas Series (row of GeoDataFrame).

        Args:
            row (pd.Series): A row from a GeoDataFrame containing parcel data.

        Returns:
            Parcel: An instance of the Parcel class populated with data from the row.
        """
        return cls(
            oidn=int(row["OIDN"]),
            uidn=int(row["UIDN"]),
            alvid=int(row["ALVID"]),
            hfdtlt=int(row["HFDTLT"]),
            lblhfdtlt=str(row["LBLHFDTLT"]),
            gewasgroep=str(row["GEWASGROEP"]),
            pm=int(row["PM"]) if row["PM"] is not None else 0,
            lblpm=str(row["LBLPM"]) if row["LBLPM"] is not None else "",
            lengte=float(row["LENGTE"]),
            oppervl=float(row["OPPERVL"]),
        )
