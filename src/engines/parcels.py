# Standard library imports
from dataclasses import dataclass

# Third-party imports
from shapely.geometry import Point
from shapely.geometry.polygon import Polygon
from shapely.strtree import STRtree
import geopandas as gpd
import pandas as pd


@dataclass
class Parcel:
    """Data class to represent a parcel with geometry and attributes."""

    geometry_wgs: Polygon
    geometry_metric: Polygon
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
            geometry_wgs=row.geometry,
            geometry_metric=row.geometry,
            oidn=row.OIDN,
            uidn=row.UIDN,
            alvid=row.ALVID,
            hfdtlt=row.HFDTLT,
            lblhfdtlt=row.LBLHFDTLT,
            gewasgroep=row.GEWASGROEP,
            pm=row.PM,
            lblpm=row.LBLPM,
            lengte=row.LENGTE,
            oppervl=row.OPPERVL,
        )


class ParcelFinderEngine:
    """Class to load parcel shapefile, build spatial index, and perform nearest-neighbor search."""

    def __init__(self, shapefile_path: str):
        self._shapefile_path = shapefile_path

        # Load the geodataframe and ensure it has a valid CRS
        self._gdf_base = gpd.read_file(self._shapefile_path)
        if self._gdf_base.crs is None:
            self._gdf_base = self._gdf_base.set_crs(epsg=3035)
        self._gdf_metric = self._gdf_base.to_crs(
            epsg=3035
        )  # metric (EPSG:3035) for distance
        self._gdf_wgs = self._gdf_base.to_crs(epsg=4326)  # WGS84 for map visualization

        # Build spatial index (very fast queries)
        tree = STRtree(self._gdf_metric.geometry)
        geom_to_index = {
            id(geom): i for i, geom in enumerate(self._gdf_metric.geometry)
        }

        # Build reliable spatial index (NOT Shapely STRtree)
        self._spatial_index = self._gdf_metric.sindex

    def find_nearest_parcel(self, lat: float, lon: float) -> int:
        """Robust nearest-neighbor search using sindex.query + distance sorting.
        Args:
            lat (float): Latitude of the point.
            lon (float): Longitude of the point.
        Returns:
            int: Index of the nearest parcel.
        """

        # Click point → WGS84 → metric
        pt_wgs = Point(lon, lat)
        pt_m = gpd.GeoSeries([pt_wgs], crs=4326).to_crs(3035).iloc[0]

        # Very small buffer to get local candidates (~200 m)
        buffer = pt_m.buffer(200)  # type: ignore

        # Query index for candidates
        candidate_idx = list(self._spatial_index.query(buffer))

        # If nothing found, expand search
        if not candidate_idx:
            buffer = pt_m.buffer(1000)  # type: ignore
            candidate_idx = list(self._spatial_index.query(buffer))

        # Compute true nearest polygon by measuring distance
        min_dist = 1e20
        best_idx = -1

        for idx in candidate_idx:
            geom = self._gdf_metric.geometry.iloc[idx]
            dist = pt_m.distance(geom)  # type: ignore
            if dist < min_dist:
                min_dist = dist
                best_idx = idx
        return best_idx

    def get_geometry_by_index(self, index: int) -> Polygon:
        """Get the geometry of a parcel by its index.
        Args:
            index (int): Index of the parcel.
        Returns:
            Polygon: Geometry of the parcel.
        """
        return self._gdf_metric.geometry.iloc[index]  # type: ignore

    def get_parcel_by_index(self, index: int) -> Parcel:
        """Get the full parcel record (geometry + attributes) by index.
        Args:
            index (int): Index of the parcel.
        Returns:
            Parcel: Full parcel record with geometry and attributes.
        """
        parcel = Parcel.from_series(self._gdf_metric.iloc[index])
        parcel.geometry_wgs = self._gdf_wgs.geometry.iloc[index]  # type: ignore
        parcel.geometry_metric = self._gdf_wgs.geometry.iloc[index]  # type: ignore
        return parcel

    def get_surrounding_parcels(
        self, index: int, parcel_filter: dict, radius: int = 1000
    ) -> list[Parcel]:
        """Get parcels surrounding a given parcel within a specified distance.
        Args:
            index (int): Index of the central parcel.
            parcel_filter (dict): Dictionary of attribute filters to apply.
            radius (float): Radius in meters to search for surrounding parcels.
        Returns:
            list[Parcel]: List of surrounding parcels.
        """
        selected_geom_m = self.get_geometry_by_index(index)
        buffer_radius = selected_geom_m.buffer(radius)
        candidate_idx = list(self._spatial_index.query(buffer_radius))
        intersecting = self._gdf_metric.iloc[candidate_idx]
        intersecting = intersecting[intersecting.intersects(buffer_radius)]

        if parcel_filter:
            for column_name, filter_value in parcel_filter.items():
                intersecting = intersecting[intersecting[column_name] == filter_value]

        return [Parcel.from_series(row) for _, row in intersecting.iterrows()]
