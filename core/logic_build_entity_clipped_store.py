# core/logic_build_entity_clipped_store.py
# VERSION ID: 03

import logging
import time
from typing import Any, Dict, List, Optional
import duckdb
import pyarrow as pa
import shapely.geometry
import shapely.wkb

from core.base_processor import BaseMapReduceProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.udfs_h3_indexing import _iter_atomic_geoms
from core.udfs_spatial import safe_register_udf
from core.utils_assertions import enforce_strict_multipart_geometry
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


def _extract_multipart_wkb_list(wkb_bytes: Optional[bytes], target_strategy: str) -> List[bytes]:
    """
    [GLOBAL-ARC-10] & [GLOBAL-ARC-22] Unpacks a WKB geometry (from ST_Intersection)
    into a list of strictly typed atomic Multi* WKB geometries matching the target topological dimension.
    """
    if wkb_bytes is None:
        return []
    try:
        geom = shapely.wkb.loads(wkb_bytes)
        if geom is None or geom.is_empty:
            return []
        parts: List[bytes] = []
        for g in _iter_atomic_geoms(geom):
            if g.is_empty:
                continue
            g_type = g.geom_type
            if target_strategy in ("polygon", "mixed") and g_type == "Polygon":
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon([g])))
            elif target_strategy in ("line", "mixed") and g_type in ("LineString", "LinearRing") and g.length > 0.0:
                line = shapely.geometry.LineString(g.coords) if g_type == "LinearRing" else g
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiLineString([line])))
            elif target_strategy in ("point", "mixed") and g_type == "Point":
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiPoint([g])))
        return parts
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _extract_multipart_wkb_list: {e}")
        raise e


def _extract_multipart_arrow_udf(wkb_col: pa.Array, strategy_col: pa.Array) -> pa.Array:
    wkbs, strategies = wkb_col.to_pylist(), strategy_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))
    single_strat = str(strategies[0]) if len(strategies) == 1 and strategies[0] is not None else None
    results = [
        _extract_multipart_wkb_list(wkbs[i], single_strat if single_strat is not None else str(strategies[i] or "mixed"))
        for i in range(len(wkbs))
    ]
    return pa.array(results, type=pa.list_(pa.binary()))


class EntityClippedStoreProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [GLOBAL-ARC-37]
    Physical H3 Cell Clipping Engine inheriting BaseMapReduceProcessor.
    Clips geometries at global.active_h3_resolution and recomputes fine child H3 indexes (e.g., h3_res10)
    per clipped fragment when an entity spans multiple active H3 cells (cell_cnt > 1).
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        h3_resolutions: Optional[List[int]] = None,
        active_h3_resolution: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.h3_resolutions: List[int] = (
            list(h3_resolutions)
            if h3_resolutions is not None
            else [int(r) for r in self.config["global.h3_resolutions"]]
        )
        self.active_h3_resolution: int = (
            int(active_h3_resolution)
            if active_h3_resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        safe_register_udf(
            self.conn, "ST_ExtractMultiParts_UDF", _extract_multipart_arrow_udf,
            [bytes, str], "BLOB[]", type="arrow", null_handling="special"
        )

    def _create_empty_output(self, source_expression: str, output_table_name: str) -> None:
        h3_sql = ", ".join([f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions])
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, 0::BIGINT AS h3_cell,
                   NULL::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme,
                   type::VARCHAR AS type, version::INTEGER AS version, misc, {h3_sql}
            FROM {source_expression} WHERE 1=0
        """)

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str) -> None:
        schema_key = f"{theme}_{feature_type}"
        mapping = SpatialIndexingProcessor.SCHEMA_MAPPING.get(schema_key, {"geom": "GEOMETRY", "strategy": "mixed"})
        strategy = mapping["strategy"]
        t0 = time.time()

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Clipped Entity Store phase.")
            self._create_empty_output(source_expression, output_table_name)
            return

        cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()]
        target_h3_col = f"h3_res{self.active_h3_resolution}"
        if target_h3_col not in cols:
            h3_cands = [c for c in cols if c.startswith("h3_res")]
            target_h3_col = h3_cands[0] if h3_cands else target_h3_col

        raw_h3 = ", ".join([f"h3_res{r}" for r in self.h3_resolutions if f"h3_res{r}" in cols])
        u_h3 = ", ".join([f"u.h3_res{r} AS h3_res{r}" for r in self.h3_resolutions if f"h3_res{r}" in cols])

        if strategy == "point":
            pt_h3_proj = ", ".join([
                f"[h3_cell]::BIGINT[] AS h3_res{r}" if r == self.active_h3_resolution
                else (f"[h3_to_parent_udf(h3_cell, {r})]::BIGINT[] AS h3_res{r}" if r < self.active_h3_resolution else f"h3_res{r}::BIGINT[] AS h3_res{r}")
                for r in self.h3_resolutions if f"h3_res{r}" in cols
            ])
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS
                WITH unnested_pts AS (
                    SELECT id AS entity_id, unnest({target_h3_col})::BIGINT AS h3_cell,
                           ST_Multi(geometry)::GEOMETRY('EPSG:3812') AS geometry, theme, type, version, misc
                           {", " + raw_h3 if raw_h3 else ""}
                    FROM {source_expression} WHERE {target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0
                )
                SELECT (entity_id || '_' || printf('%x', h3_cell) || '_1')::VARCHAR AS id,
                       entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell,
                       geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme,
                       type::VARCHAR AS type, version::INTEGER AS version, misc
                       {", " + pt_h3_proj if pt_h3_proj else ""}
                FROM unnested_pts
            """)
        else:
            clip_h3_proj = ", ".join([
                f"[h3_cell]::BIGINT[] AS h3_res{r}" if r == self.active_h3_resolution
                else (
                    f"[h3_to_parent_udf(h3_cell, {r})]::BIGINT[] AS h3_res{r}"
                    if r < self.active_h3_resolution
                    else (
                        f"CASE WHEN cell_cnt = 1 THEN h3_res{r}::BIGINT[] "
                        f"ELSE h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')), {r})::BIGINT[] END AS h3_res{r}"
                    )
                )
                for r in self.h3_resolutions if f"h3_res{r}" in cols
            ])
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS
                WITH unnested_entities AS (
                    SELECT id AS entity_id, len({target_h3_col}) AS cell_cnt, unnest({target_h3_col})::BIGINT AS h3_cell,
                           geometry,
                           CASE WHEN '{strategy}' != 'mixed' THEN '{strategy}'
                                WHEN ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON') THEN 'polygon'
                                WHEN ST_GeometryType(geometry) IN ('LINESTRING', 'MULTILINESTRING') THEN 'line'
                                ELSE 'point' END AS eff_strategy,
                           theme, type, version, misc {", " + raw_h3 if raw_h3 else ""}
                    FROM {source_expression} WHERE {target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0
                ),
                distinct_cells AS (
                    SELECT DISTINCT h3_cell, ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_cell)), 'OGC:CRS84', 'EPSG:3812') AS cell_geom_3812
                    FROM unnested_entities WHERE cell_cnt > 1
                ),
                intersected AS (
                    SELECT u.entity_id, u.cell_cnt, u.h3_cell,
                           CASE WHEN u.cell_cnt = 1 THEN [ST_AsWKB(ST_Multi(u.geometry))]
                                ELSE ST_ExtractMultiParts_UDF(ST_AsWKB(ST_Intersection(u.geometry, c.cell_geom_3812)), u.eff_strategy)
                           END AS parts_wkb,
                           u.theme, u.type, u.version, u.misc {", " + u_h3 if u_h3 else ""}
                    FROM unnested_entities u LEFT JOIN distinct_cells c ON u.h3_cell = c.h3_cell
                ),
                dumped AS (
                    SELECT entity_id, cell_cnt, h3_cell, ST_GeomFromWKB(unnest(parts_wkb)) AS part_geom,
                           theme, type, version, misc {", " + raw_h3 if raw_h3 else ""}
                    FROM intersected WHERE parts_wkb IS NOT NULL AND len(parts_wkb) > 0
                ),
                numbered AS (
                    SELECT entity_id, cell_cnt, h3_cell, row_number() OVER (PARTITION BY entity_id, h3_cell) AS part_idx,
                           ST_Multi(part_geom)::GEOMETRY('EPSG:3812') AS geometry,
                           theme, type, version, misc {", " + raw_h3 if raw_h3 else ""}
                    FROM dumped WHERE part_geom IS NOT NULL AND ST_IsEmpty(part_geom) = FALSE
                )
                SELECT (entity_id || '_' || printf('%x', h3_cell) || '_' || CAST(part_idx AS VARCHAR))::VARCHAR AS id,
                       entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell,
                       geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme,
                       type::VARCHAR AS type, version::INTEGER AS version, misc
                       {", " + clip_h3_proj if clip_h3_proj else ""}
                FROM numbered
            """)

        log_perf("Physical H3 Cell Clipping & Multipart Dump", t0, schema_key, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])