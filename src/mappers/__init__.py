"""EmergenceMapper class for mapping and analyzing spatial units."""

# Standard library imports
import logging
import tempfile

# Third-party imports
import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd

# LOcal imports
from remoteapis.gbif import Detection


class EmergenceMapper:
    """Class to handle spatial unit mapping and analysis."""

    def __init__(self, spatial_unit_shapefile_path: str):
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)
        self._logger.info(
            "Loading spatial units from shapefile: %s", spatial_unit_shapefile_path
        )
        self.administrative_units_gdf = gpd.read_file(spatial_unit_shapefile_path)
        self.administrative_units_gdf["geometry"] = self.administrative_units_gdf[
            "geometry"
        ].buffer(0)
        self.administrative_units_gdf = self.administrative_units_gdf.to_crs(
            "EPSG:4326"
        )

    def get_spatial_units(self) -> gpd.GeoDataFrame:
        """Get the spatial units
        Returns:
            A GeoDataFrame containing the spatial units
        """
        if self.administrative_units_gdf.crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")
        return self.administrative_units_gdf

    def get_spatial_unit(self, lat: float, lon: float) -> dict | None:
        """Get the spatial unit for the given latitude and longitude.
        Params:
            lat: Latitude of the location.
            lon: Longitude of the location.
        Returns:
            The name of the spatial unit containing the point, or None if not found.
        """
        if self.administrative_units_gdf.crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")

        # Input coordinates are latitude/longitude (WGS84).
        point = gpd.points_from_xy([lon], [lat])
        point_gdf = gpd.GeoDataFrame(geometry=point, crs="EPSG:4326").to_crs(
            self.administrative_units_gdf.crs
        )

        joined_gdf = gpd.sjoin(
            point_gdf,
            self.administrative_units_gdf[["LAU_NAME", "geometry"]],
            how="inner",
            predicate="intersects",
        )

        if not joined_gdf.empty:
            return dict(joined_gdf.iloc[0])
        return None

    def add_heatmap_column(
        self, locations: list[tuple[float, float]], column_name: str = "heatmap"
    ) -> gpd.GeoDataFrame:
        """Add a heatmap column to the administrative units GeoDataFrame based on the provided locations.
        Params:
            locations: A list of (latitude, longitude) tuples representing the locations.
            column_name: The name of the new heatmap column to be added.
        Returns:
            A GeoDataFrame with the new heatmap column added.
        """
        if self.administrative_units_gdf.crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")

        result_gdf = self.administrative_units_gdf.copy()

        # Create a GeoDataFrame from the input locations
        points = gpd.points_from_xy(
            [lon for lat, lon in locations], [lat for lat, lon in locations]
        )
        points_gdf = gpd.GeoDataFrame(geometry=points, crs="EPSG:4326").to_crs(
            self.administrative_units_gdf.crs
        )

        # Perform spatial join to count emergences within each administrative unit
        joined_gdf = gpd.sjoin(
            result_gdf,
            points_gdf,
            how="left",
            predicate="intersects",
        )

        # Count emergences and add as a new column
        heatmap_counts = joined_gdf.groupby(joined_gdf.index).size()
        result_gdf[column_name] = (
            result_gdf.index.map(heatmap_counts.get).fillna(0).astype(int)
        )

        return result_gdf

    def add_first_detection_date_column(
        self,
        detections: list[Detection],
        column_name: str = "first_detection_date",
    ) -> gpd.GeoDataFrame:
        """Add the first detection date per spatial unit.
        Params:
            detections: Detection list with coordinates and event dates.
            column_name: Output column name for first detection date (YYYY-MM-DD).
        Returns:
            A GeoDataFrame with the first detection date per region.
        """
        if self.administrative_units_gdf.crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")

        result_gdf = self.administrative_units_gdf.copy()
        result_gdf[column_name] = None

        detection_records = []
        for detection in detections:
            if (
                detection.decimal_latitude is None
                or detection.decimal_longitude is None
                or detection.event_date is None
            ):
                continue
            detection_records.append(
                {
                    "event_date": detection.event_date,
                    "decimal_latitude": detection.decimal_latitude,
                    "decimal_longitude": detection.decimal_longitude,
                }
            )

        if not detection_records:
            return result_gdf

        detection_df = pd.DataFrame(detection_records)
        detection_df["event_date"] = pd.to_datetime(
            detection_df["event_date"], errors="coerce", utc=True
        ).dt.floor("D")
        detection_df = detection_df.dropna(subset=["event_date"])
        if detection_df.empty:
            return result_gdf

        target_crs = result_gdf.crs
        if target_crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")

        points_gdf = gpd.GeoDataFrame(
            detection_df,
            geometry=gpd.points_from_xy(
                detection_df["decimal_longitude"], detection_df["decimal_latitude"]
            ),
            crs="EPSG:4326",
        ).to_crs(target_crs)

        zone_label_column = None
        for candidate in ["LAU_NAME", "NAME", "name", "NAAM"]:
            if candidate in result_gdf.columns:
                zone_label_column = candidate
                break
        if zone_label_column is None:
            object_columns = [
                col
                for col in result_gdf.columns
                if col != "geometry" and pd.api.types.is_object_dtype(result_gdf[col])
            ]
            zone_label_column = (
                object_columns[0] if object_columns else result_gdf.columns[0]
            )

        zones_gdf = result_gdf[[zone_label_column, "geometry"]].rename(
            columns={zone_label_column: "zone_name"}
        )
        joined = gpd.sjoin(points_gdf, zones_gdf, how="inner", predicate="intersects")
        if joined.empty:
            return result_gdf

        first_detection_by_zone = (
            joined.groupby("zone_name")["event_date"].min().dt.strftime("%Y-%m-%d")
        )
        result_gdf[column_name] = result_gdf[zone_label_column].map(
            first_detection_by_zone
        )

        return result_gdf

    def generate_detection_timeseries_graph(
        self,
        detections: list[Detection],
        start_date: str,
        end_date: str,
        aggregate_days: int = 1,
        use_regions: bool = True,
        split_life_stages: bool = False,
    ) -> str:
        """Generate a per-zone daily detection line graph and return the output image path.
        Params:
            detections: A list of detection objects containing coordinates and event dates.
            start_date: Start date in YYYY-MM-DD format.
            end_date: End date in YYYY-MM-DD format.
        Returns:
            Path to the generated PNG image.
        """
        if self.administrative_units_gdf.crs is None:
            raise RuntimeError("Administrative units layer has no CRS defined")
        if aggregate_days < 1:
            raise ValueError("aggregate_days must be >= 1")

        points_records = []
        for detection in detections:
            if (
                detection.decimal_latitude is None
                or detection.decimal_longitude is None
                or detection.event_date is None
            ):
                continue
            points_records.append(
                {
                    "event_date": detection.event_date,
                    "decimal_latitude": detection.decimal_latitude,
                    "decimal_longitude": detection.decimal_longitude,
                    "life_stage": detection.life_stage,
                }
            )

        if not points_records:
            raise ValueError("No valid emergences available to build detection graph")

        points_df = pd.DataFrame(points_records)
        points_df["event_date"] = pd.to_datetime(
            points_df["event_date"], errors="coerce", utc=True
        ).dt.floor("D")
        points_df = points_df.dropna(subset=["event_date"])
        points_df["life_stage"] = (
            points_df["life_stage"]
            .fillna("unknown")
            .astype(str)
            .str.strip()
            .replace("", "unknown")
        )

        if points_df.empty:
            raise ValueError("No emergences with a valid event_date to build graph")

        points_gdf = None
        if use_regions:
            points_gdf = gpd.GeoDataFrame(
                points_df,
                geometry=gpd.points_from_xy(
                    points_df["decimal_longitude"], points_df["decimal_latitude"]
                ),
                crs="EPSG:4326",
            ).to_crs(self.administrative_units_gdf.crs)

        if split_life_stages:
            if use_regions:
                if points_gdf is None:
                    raise RuntimeError("Points GeoDataFrame was not initialized")
                joined = gpd.sjoin(
                    points_gdf,
                    self.administrative_units_gdf[["geometry"]],
                    how="inner",
                    predicate="intersects",
                )

                if joined.empty:
                    raise ValueError(
                        "No emergences intersect with configured spatial units"
                    )

                series_df = joined[["event_date", "life_stage"]].copy()
            else:
                series_df = points_df[["event_date", "life_stage"]].copy()

            series_df = series_df.rename(columns={"life_stage": "series_name"})
            legend_title = "Life Stage"
        elif use_regions:
            zone_label_column = None
            for candidate in ["LAU_NAME", "NAME", "name", "NAAM"]:
                if candidate in self.administrative_units_gdf.columns:
                    zone_label_column = candidate
                    break
            if zone_label_column is None:
                object_columns = [
                    col
                    for col in self.administrative_units_gdf.columns
                    if col != "geometry"
                    and pd.api.types.is_object_dtype(self.administrative_units_gdf[col])
                ]
                zone_label_column = (
                    object_columns[0]
                    if object_columns
                    else self.administrative_units_gdf.columns[0]
                )
            zones_gdf = self.administrative_units_gdf[
                [zone_label_column, "geometry"]
            ].rename(columns={zone_label_column: "zone_name"})

            if points_gdf is None:
                raise RuntimeError("Points GeoDataFrame was not initialized")
            joined = gpd.sjoin(
                points_gdf,
                zones_gdf,
                how="inner",
                predicate="intersects",
            )

            if joined.empty:
                raise ValueError(
                    "No emergences intersect with configured spatial units"
                )

            series_df = (
                joined[["event_date", "zone_name"]]
                .copy()
                .rename(columns={"zone_name": "series_name"})
            )
            legend_title = "Zone"
        else:
            series_df = points_df[["event_date"]].copy()
            series_df["series_name"] = "All detections"
            legend_title = "Series"

        daily_counts = (
            series_df.groupby(["series_name", "event_date"])
            .size()
            .rename("count")
            .reset_index()
        )

        start_ts = pd.Timestamp(start_date, tz="UTC")
        end_ts = pd.Timestamp(end_date, tz="UTC")

        if aggregate_days > 1:
            # Build bins relative to the requested start date (not calendar-aligned).
            day_offsets = (daily_counts["event_date"] - start_ts).dt.days
            bucket_offsets = (day_offsets // aggregate_days) * aggregate_days
            daily_counts["event_date"] = start_ts + pd.to_timedelta(
                bucket_offsets, unit="D"
            )
            daily_counts = daily_counts.groupby(
                ["series_name", "event_date"], as_index=False
            )["count"].sum()

        # Plot all zones in one graph, filling missing days with zero.
        freq = "D" if aggregate_days == 1 else f"{aggregate_days}D"
        date_index = pd.date_range(start=start_ts, end=end_ts, freq=freq, tz="UTC")
        zone_names = sorted(daily_counts["series_name"].dropna().unique())
        fig, ax = plt.subplots(figsize=(16, 8))

        for zone_name in zone_names:
            zone_daily = (
                daily_counts[daily_counts["series_name"] == zone_name]
                .set_index("event_date")["count"]
                .reindex(date_index, fill_value=0)
            )
            ax.plot(
                zone_daily.index, zone_daily.values, linewidth=1.8, label=str(zone_name)
            )

        title_suffix = ""
        if split_life_stages:
            title_suffix = " By Life Stage"
        elif use_regions:
            title_suffix = " By Geographical Zone"

        if aggregate_days == 1:
            ax.set_title(f"Detections Per Day{title_suffix}")
        else:
            ax.set_title(f"Detections Per {aggregate_days} Days{title_suffix}")
        ax.set_ylabel("Detections")
        ax.set_xlabel("Date")
        ax.grid(alpha=0.3)
        ax.tick_params(axis="x", rotation=45)
        ax.legend(title=legend_title, loc="upper left", bbox_to_anchor=(1.02, 1.0))
        fig.tight_layout()

        _, output_path = tempfile.mkstemp(
            prefix="detection_graph_",
            suffix=".png",
            dir=tempfile.gettempdir(),
        )
        fig.savefig(output_path, dpi=150, bbox_inches="tight")
        plt.close(fig)

        return output_path


if __name__ == "__main__":
    # Example usage
    mapper = EmergenceMapper("src/resources/administrative_units/LAU_Flanders.shp")
    administrative_unit = mapper.get_spatial_unit(
        50.982932447767546, 3.7587145707385408
    )
    print(administrative_unit)
