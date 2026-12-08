from __future__ import annotations

import logging

import geopandas as gpd
import pandas as pd
from pandas.api.types import is_integer_dtype
from shapely.geometry import Polygon, MultiPolygon

from ast_engine.utils.spatial_checks import  check_polygon_frame
from ast_engine.utils.exceptions import (
    DataCRSError,
    SpatialDataError,
    SpatialGeometryError,
)
from .exceptions import (
    AOIPartBuildError,
)
from .models import AOIPart
from .constants import SOURCE_ROW_COLUMN

from shared_models.models import PartPolicy

logger = logging.getLogger(__name__)

class AOIPartBuilder:
    """
    Builds one AOIPart per polygon part from a normalized AOI GeoDataFrame.

    Stage contract:
    - Input has already been normalized.
    - Input has already been conformed to the target projected CRS.
    - Input has already been restricted to valid polygonal geometry.
    - Output parts should each contain one Polygon geometry.
    """

    def build_parts(
        self,
        *,
        aoi_id: str,
        gdf: gpd.GeoDataFrame,
        part_policy: PartPolicy = "multi_part",
    ) -> tuple[AOIPart, ...]:
        """
        Build AOIPart objects from a normalized AOI GeoDataFrame.

        Expected lower-level spatial/data/geometry errors are wrapped as
        AOIPartBuildError so callers know the part-building stage failed.
        Unexpected errors are allowed to bubble up to the builder as unexpected.
        """
        try:
            # Run check in strict mode to ensure the normalized AOI is ready for part building.
            # Will fail if the normalized AOI is missing a CRS, has null/empty geometry, or has non-polygon geometry.
            self._check_input_gdf(
                gdf,
                aoi_id=aoi_id
            )

            rows = gdf.copy()
            rows[SOURCE_ROW_COLUMN] = rows.index

            if part_policy == "exploded":
                column_order = rows.columns
                rows = rows.explode(ignore_index=True)
                rows = rows.loc[:, column_order]
            elif part_policy != "multi_part":
                raise AOIPartBuildError(f"Unsupported part policy: {part_policy!r}.")

            parts = self._build_parts_from_rows(rows, aoi_id=aoi_id, part_policy=part_policy)

            logger.debug(
                "AOI parts summary | aoi_id=%s | part_count=%s | total_area_ha=%.4f | "
                "total_vertices=%s | has_z=%s | has_m=%s",
                aoi_id,
                len(parts),
                sum(part.area_ha for part in parts),
                sum(part.vertex_count for part in parts),
                any(part.has_z for part in parts),
                any(part.has_m for part in parts),
            )

            return parts

        except AOIPartBuildError:
            raise

        except (
            SpatialDataError,
            DataCRSError,
            SpatialGeometryError,
        ) as exc:
            raise AOIPartBuildError(
                f"AOI part building failed for {aoi_id!r}: {exc}"
            ) from exc

    def _check_input_gdf(
        self,
        gdf: gpd.GeoDataFrame,
        *,
        aoi_id: str,
    ) -> None:
        check_polygon_frame(
            gdf,
            label="Normalized AOI for parts building",
            require_metric=True
        )

        if SOURCE_ROW_COLUMN in gdf.columns:
            raise SpatialDataError(
                f"AOI {aoi_id!r} contains reserved column "
                f"{SOURCE_ROW_COLUMN!r}."
            )
        
        index = gdf.index

        if (
            not is_integer_dtype(index.dtype)
            or not index.equals(pd.RangeIndex(len(gdf)))
        ):
            raise SpatialDataError(
                f"Normalized AOI {aoi_id!r} must have a consecutive "
                "zero-based integer index."
            )

    def _build_parts_from_rows(
        self,
        rows: gpd.GeoDataFrame,
        *,
        aoi_id: str,
        part_policy: PartPolicy,
    ) -> tuple[AOIPart, ...]:
        parts: list[AOIPart] = []
        
        geometry_column = rows.geometry.name

        for row_index, row in rows.iterrows():
            part_index = int(row_index) + 1
            part_id = f"{aoi_id}_part_{part_index:04d}"

            geom = row[geometry_column]

            self._check_part_geometry(
                geom,
                part_id=part_id,
                part_policy=part_policy,
            )

            source_row = int(row[SOURCE_ROW_COLUMN])
            part_gdf = rows.iloc[[int(row_index)]].drop(columns=[SOURCE_ROW_COLUMN])

            part = AOIPart.from_gdf(
                parent_aoi_id=aoi_id,
                part_index=part_index,
                source_row=source_row,
                gdf=part_gdf,
                part_id=part_id,
            )

            parts.append(part)

        if not parts:
            raise SpatialGeometryError(
                f"AOI {aoi_id!r} produced no AOI parts."
            )

        return tuple(parts)

    def _check_part_geometry(self, geom, *, part_id: str, part_policy: PartPolicy) -> None:
        if geom is None or geom.is_empty:
            raise SpatialGeometryError(f"AOI part {part_id!r} has null or empty geometry.")

        if not isinstance(geom, (Polygon, MultiPolygon)):
            raise SpatialGeometryError(
                f"AOI part {part_id!r} must be polygonal; got {geom.geom_type!r}."
            )

        if part_policy == "exploded" and not isinstance(geom, Polygon):
            raise SpatialGeometryError(
                f"Exploded AOI part {part_id!r} must be a Polygon; got {geom.geom_type!r}."
            )

        if not geom.is_valid:
            raise SpatialGeometryError(f"AOI part {part_id!r} has invalid geometry.")

    def _single_part_gdf(
        self,
        row: gpd.GeoDataFrame,
        *,
        row_index: int,
    ) -> gpd.GeoDataFrame:
        """
        Return a one-row GeoDataFrame for a single AOI part.

        Preserves any non-geometry attributes from the exploded AOI.
        """
        part_gdf = row.iloc[[row_index]].copy()
        part_gdf = part_gdf.set_geometry(
            row.geometry.name,
            crs=row.crs,
        )

        return part_gdf.reset_index(drop=True)