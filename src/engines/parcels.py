"""Module to handle parcel data loading, spatial indexing, and nearest-neighbor search."""

# Standard library imports
import json
import logging
import tempfile
from pathlib import Path

# Third-party imports
import numpy as np
from shapely.geometry import Point
from shapely.geometry.polygon import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
import geopandas as gpd
import rasterio
from rasterio import features
from rasterio.enums import MergeAlg
from rasterio.transform import from_origin

# Local imports
from structures.parcel import Parcel, ParcelGeometry


class ParcelFinderEngine:
    """Class to load parcel shapefile, build spatial index, and perform nearest-neighbor search."""

    def __init__(self, shapefile_path: str, flanders_mask_path: str | None = None):
        self._shapefile_path = shapefile_path
        self._flanders_mask_path = flanders_mask_path
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)
        self._logger.info("Loading parcel shapefile from %s", self._shapefile_path)

        # Load the geodataframe and ensure it has a valid CRS
        self._gdf_base = gpd.read_file(self._shapefile_path)
        if self._gdf_base.crs is None:
            self._gdf_base = self._gdf_base.set_crs(epsg=3035)
        self._gdf_metric = self._gdf_base.to_crs(
            epsg=3035
        )  # metric (EPSG:3035) for distance
        self._gdf_wgs = self._gdf_base.to_crs(epsg=4326)  # WGS84 for map visualization
        self._flanders_mask_wgs = self._load_flanders_mask(self._flanders_mask_path)

        # Build reliable spatial index (NOT Shapely STRtree)
        self._spatial_index = self._gdf_metric.sindex

    def _load_flanders_mask(
        self, flanders_mask_path: str | None
    ) -> BaseGeometry | None:
        """Load and dissolve the Flanders boundary geometry in WGS84 if available.
        Args:
            flanders_mask_path (str | None): Optional path to the Flanders boundary shapefile
        Returns:
            Polygon | None: Dissolved Flanders boundary geometry in WGS84, or None if not available.
        """
        if flanders_mask_path is None:
            return None

        boundary_path = Path(flanders_mask_path)
        if not boundary_path.exists():
            self._logger.warning(
                "Flanders boundary file not found at %s", boundary_path
            )
            return None

        boundary_gdf = gpd.read_file(boundary_path)
        if boundary_gdf.empty:
            self._logger.warning("Flanders boundary file is empty: %s", boundary_path)
            return None

        if boundary_gdf.crs is None:
            self._logger.warning(
                "Flanders boundary has no CRS; skipping strict outside-Flanders masking."
            )
            return None

        boundary_wgs = boundary_gdf.to_crs(epsg=4326)
        geom_types = set(boundary_wgs.geom_type.unique())

        if geom_types.issubset({"LineString", "MultiLineString"}):
            polygons = list(polygonize(boundary_wgs.geometry))
            if not polygons:
                self._logger.warning(
                    "Could not polygonize Flanders boundary contours from %s",
                    boundary_path,
                )
                return None
            return unary_union(polygons)

        return boundary_wgs.geometry.union_all()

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
        return parcel

    def get_parcel_geometry_by_index(self, index: int) -> ParcelGeometry:
        """Get the geometry of a parcel by its index in both WGS84 and metric coordinate systems.
        Args:
            index (int): Index of the parcel.
        Returns:
            ParcelGeometry: Geometry of the parcel in both coordinate systems.
        """
        return ParcelGeometry(
            geometry_wgs=self._gdf_wgs.geometry.iloc[index],  # type: ignore
            geometry_metric=self._gdf_metric.geometry.iloc[index],  # type: ignore
        )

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

    def determine_overlap_in_radius(
        self, index: int, parcel_filter: dict, radius: int = 1000
    ) -> tuple[float, float]:
        """Determine the overlap of parcels within a specified radius around a given parcel.
        Args:
            index (int): Index of the central parcel.
            parcel_filter (dict): Dictionary of attribute filters to apply to surrounding parcels.
            radius (float): Radius in meters to search for surrounding parcels.
        Returns:
            tuple[float, float]: A tuple containing the area of overlap in square meters and the ratio of the central parcel's area that is overlapped.
        """
        selected_geom_m = self.get_geometry_by_index(index)
        buffer_radius = selected_geom_m.buffer(radius)
        candidate_idx = list(self._spatial_index.query(buffer_radius))
        intersecting = self._gdf_metric.iloc[candidate_idx]
        intersecting = intersecting[intersecting.intersects(buffer_radius)]

        # Calculate total overlap area and matching overlap area based on the filter criteria
        total_overlap_area = 0.0
        matching_overlap_area = 0.0
        for _, row in intersecting.iterrows():
            overlap_area = buffer_radius.intersection(row.geometry).area
            total_overlap_area += overlap_area

            # Check if this parcel matches the filter criteria
            match = True
            for column_name, filter_value in parcel_filter.items():
                if row[column_name] != filter_value:
                    match = False
                    break

            # If it matches, add its overlap area to the matching total
            if match:
                matching_overlap_area += overlap_area

        return (
            matching_overlap_area,
            (
                matching_overlap_area / total_overlap_area
                if total_overlap_area > 0
                else 0.0
            ),
        )

    def build_colored_geojson(
        self, index: int, parcel_filter: dict, radius: int = 1000
    ) -> dict:
        """Build a color-coded GeoJSON payload for parcel visualization.
        Args:
            index (int): Index of the matching parcel.
            parcel_filter (dict): Dictionary of attribute filters for surrounding parcels.
            radius (float): Radius in meters to search for surrounding parcels.
        Returns:
            dict: GeoJSON FeatureCollection with style properties.
        """
        selected_geom_m = self.get_geometry_by_index(index)
        buffer_radius = selected_geom_m.buffer(radius)
        candidate_idx = list(self._spatial_index.query(buffer_radius))
        intersecting = self._gdf_metric.iloc[candidate_idx]
        intersecting = intersecting[intersecting.intersects(buffer_radius)]

        surrounding_idx = set()
        if parcel_filter:
            for column_name, filter_value in parcel_filter.items():
                matching = intersecting[intersecting[column_name] == filter_value]
                surrounding_idx.update(matching.index.tolist())

        geojson_df = self._gdf_wgs.loc[intersecting.index, ["geometry"]].copy()
        geojson_df["parcel_index"] = geojson_df.index.astype(int)
        geojson_df["fill_color"] = "yellow"
        geojson_df["feature_group"] = "other"

        if surrounding_idx:
            geojson_df.loc[list(surrounding_idx), "fill_color"] = "green"
            geojson_df.loc[list(surrounding_idx), "feature_group"] = "surrounding"

        geojson_df.loc[index, "fill_color"] = "red"
        geojson_df.loc[index, "feature_group"] = "matching"

        self._logger.info(
            "Prepared GeoJSON DataFrame with %s features", len(geojson_df)
        )
        geojson_blob = json.loads(geojson_df.to_json())

        return geojson_blob

    @staticmethod
    def _gaussian_kernel_1d(sigma: float) -> np.ndarray:
        """Create a normalized 1D Gaussian kernel."""
        radius = max(1, int(np.ceil(3.0 * sigma)))
        axis = np.arange(-radius, radius + 1, dtype=np.float32)
        kernel = np.exp(-(axis**2) / (2.0 * sigma**2))
        kernel /= kernel.sum()
        return kernel.astype(np.float32)

    def _gaussian_blur(self, data: np.ndarray, sigma: float) -> np.ndarray:
        """Apply separable Gaussian blur using NumPy only."""
        if sigma <= 0:
            return data

        kernel = self._gaussian_kernel_1d(sigma)
        radius = (len(kernel) - 1) // 2

        padded_x = np.pad(data, ((0, 0), (radius, radius)), mode="edge")
        blurred_x = np.apply_along_axis(
            lambda row: np.convolve(row, kernel, mode="valid"),
            axis=1,
            arr=padded_x,
        )

        padded_y = np.pad(blurred_x, ((radius, radius), (0, 0)), mode="edge")
        blurred = np.apply_along_axis(
            lambda col: np.convolve(col, kernel, mode="valid"),
            axis=0,
            arr=padded_y,
        )

        return blurred.astype(np.float32)

    def generate_potato_heatmap_tiff(
        self,
        resolution_deg: float = 0.001,
        output_path: str | None = None,
        parcel_filter: dict | None = None,
        smooth_sigma_pixels: float = 1.5,
        supersample_factor: float = 2.0,
    ) -> str:
        """Generate a GeoTIFF heatmap of potato field density in Flanders.
        Args:
            resolution_deg (float): Pixel size in degrees in WGS84.
            output_path (str | None): Optional output file path.
            parcel_filter (dict | None): Optional attribute filter for field selection.
            smooth_sigma_pixels (float): Gaussian blur sigma in pixels (0 disables smoothing).
            supersample_factor (float): Internal resolution multiplier before smoothing.
                Values > 1 reduce pixelation by rasterizing on a finer grid.
        Returns:
            str: Absolute path to the generated GeoTIFF file.
        """
        if resolution_deg <= 0:
            raise ValueError("resolution_deg must be greater than 0")
        if smooth_sigma_pixels < 0:
            raise ValueError("smooth_sigma_pixels must be >= 0")
        if supersample_factor < 1.0:
            raise ValueError("supersample_factor must be >= 1.0")

        filter_values = parcel_filter or {"GEWASGROEP": "Aardappelen"}
        filtered = self._gdf_wgs
        for column_name, filter_value in filter_values.items():
            filtered = filtered[filtered[column_name] == filter_value]

        if filtered.empty:
            raise ValueError("No parcels found for the provided filter.")

        if self._flanders_mask_wgs is not None:
            minx, miny, maxx, maxy = self._flanders_mask_wgs.bounds
        else:
            minx, miny, maxx, maxy = filtered.total_bounds

        processing_resolution_deg = resolution_deg / supersample_factor
        width = max(1, int(np.ceil((maxx - minx) / processing_resolution_deg)))
        height = max(1, int(np.ceil((maxy - miny) / processing_resolution_deg)))
        transform = from_origin(
            minx,
            maxy,
            processing_resolution_deg,
            processing_resolution_deg,
        )
        heatmap = np.zeros((height, width), dtype=np.uint16)

        features.rasterize(
            ((geom, 1.0) for geom in filtered.geometry),
            out=heatmap,
            out_shape=(height, width),
            transform=transform,
            fill=0,
            merge_alg=MergeAlg.add,
            all_touched=True,
            dtype="uint16",
        )

        heatmap_float = heatmap.astype(np.float32)
        if smooth_sigma_pixels > 0:
            heatmap_float = self._gaussian_blur(heatmap_float, smooth_sigma_pixels)

        max_value = float(heatmap_float.max())
        if max_value > 0:
            heatmap_float = (heatmap_float / max_value) * 255.0
        heatmap_u8 = np.clip(heatmap_float, 0, 255).astype(np.uint8)

        valid_mask = np.ones((height, width), dtype=np.uint8) * 255
        if self._flanders_mask_wgs is not None:
            mask_array = np.zeros((height, width), dtype=np.uint8)
            features.rasterize(
                ((self._flanders_mask_wgs, 1),),
                out=mask_array,
                out_shape=(height, width),
                transform=transform,
                fill=0,
                all_touched=True,
                dtype="uint8",
            )
            valid_mask = (mask_array * 255).astype(np.uint8)
            heatmap_u8[mask_array == 0] = 0

        if not output_path:
            temp_dir = Path(tempfile.gettempdir())
            output_path = str(temp_dir / "flanders_potato_heatmap.tif")

        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with rasterio.open(
            output_file,
            "w",
            driver="GTiff",
            height=height,
            width=width,
            count=1,
            dtype=heatmap_u8.dtype,
            crs="EPSG:4326",
            transform=transform,
            compress="lzw",
        ) as dataset:
            dataset.write(heatmap_u8, 1)
            dataset.write_mask(valid_mask)
            dataset.write_colormap(
                1,
                {
                    0: (0, 0, 0, 0),
                    1: (255, 255, 178, 255),
                    64: (254, 204, 92, 255),
                    128: (253, 141, 60, 255),
                    192: (240, 59, 32, 255),
                    255: (189, 0, 38, 255),
                },
            )

        self._logger.info(
            "Generated potato heatmap TIFF: %s (%sx%s, res=%.6f deg)",
            output_file,
            width,
            height,
            processing_resolution_deg,
        )
        return str(output_file)
