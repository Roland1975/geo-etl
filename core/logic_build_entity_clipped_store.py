# core/logic_build_entity_clipped_store.py
# VERSION ID: 05

import logging
import math
import multiprocessing
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.udfs_geom_wkb import _extract_multipart_wkb_list, _extract_multipart_arrow_udf
from core.utils_assertions import enforce_strict_multipart_geometry
from core.utils_execution import log_perf
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)

__all__ = ["EntityClippedStoreProcessor", "_extract_multipart_wkb_list", "_extract_multipart_arrow_udf"]


class EntityClippedStoreProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-31], [GLOBAL-ARC-37], [GLOBAL-ARC-42],
    [GLOBAL-ARC-43], [GLOBAL-ARC-44] & [GLOBAL-ARC-48]
    Physical H3 Cell Clipping Engine inheriting BaseMapReduceProcessor.
    Distributes C++ ST_Intersection, ST_ExtractMultiParts_UDF, and child H3 indexing across
    isolated 'spawn' worker processes and assembles chunks via a Zero-RAM virtual VIEW.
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

    def _create_empty_output(self, source_expression: str, output_table_name: str, stream_view: bool = False) -> None:
        h3_sql = ", ".join([f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions])
        rel_kw = "VIEW" if stream_view else "TABLE"
        self.conn.execute(f"""
            CREATE {rel_kw} {output_table_name} AS
            SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, 0::BIGINT AS h3_cell,
                   NULL::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme,
                   type::VARCHAR AS type, version::INTEGER AS version, misc, {h3_sql}
            FROM {source_expression} WHERE 1=0
        """)

    @staticmethod
    def _process_chunk(
        batch_ids: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        prepped_expr: str,
        chunks_dir: Path,
        strategy: str,
        h3_resolutions: List[int],
        active_h3_resolution: int,
        target_h3_col: str,
        cols: List[str],
        schema_key: str
    ) -> Tuple[int, int]:
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"clip_worker_{schema_key}_{chunk_id}",
            throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        try:
            batch_ids_str = ", ".join(str(b) for b in batch_ids)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            raw_h3 = ", ".join([f"h3_res{r}" for r in h3_resolutions if f"h3_res{r}" in cols])
            u_h3 = ", ".join([f"u.h3_res{r} AS h3_res{r}" for r in h3_resolutions if f"h3_res{r}" in cols])

            if strategy == "point":
                pt_h3_proj = ", ".join([
                    f"[h3_cell]::BIGINT[] AS h3_res{r}" if r == active_h3_resolution
                    else (f"[h3_to_parent_udf(h3_cell, {r})]::BIGINT[] AS h3_res{r}" if r < active_h3_resolution else f"h3_res{r}::BIGINT[] AS h3_res{r}")
                    for r in h3_resolutions if f"h3_res{r}" in cols
                ])
                select_sql = f"""
                    WITH unnested_pts AS (
                        SELECT id AS entity_id, unnest({target_h3_col})::BIGINT AS h3_cell,
                               ST_Multi(geometry)::GEOMETRY('EPSG:3812') AS geometry, theme, type, version, misc
                               {", " + raw_h3 if raw_h3 else ""}
                        FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})
                    )
                    SELECT (entity_id || '_' || printf('%x', h3_cell) || '_1')::VARCHAR AS id,
                           entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell,
                           geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme,
                           type::VARCHAR AS type, version::INTEGER AS version, misc
                           {", " + pt_h3_proj if pt_h3_proj else ""}
                    FROM unnested_pts
                """
            else:
                clip_h3_proj = ", ".join([
                    f"[h3_cell]::BIGINT[] AS h3_res{r}" if r == active_h3_resolution
                    else (
                        f"[h3_to_parent_udf(h3_cell, {r})]::BIGINT[] AS h3_res{r}"
                        if r < active_h3_resolution
                        else f"CASE WHEN cell_cnt = 1 THEN h3_res{r}::BIGINT[] ELSE h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')), {r})::BIGINT[] END AS h3_res{r}"
                    )
                    for r in h3_resolutions if f"h3_res{r}" in cols
                ])
                select_sql = f"""
                    WITH unnested_entities AS (
                        SELECT id AS entity_id, len({target_h3_col}) AS cell_cnt, unnest({target_h3_col})::BIGINT AS h3_cell, geometry,
                               CASE WHEN '{strategy}' != 'mixed' THEN '{strategy}'
                                    WHEN ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON') THEN 'polygon'
                                    WHEN ST_GeometryType(geometry) IN ('LINESTRING', 'MULTILINESTRING') THEN 'line'
                                    ELSE 'point' END AS eff_strategy,
                               theme, type, version, misc {", " + raw_h3 if raw_h3 else ""}
                        FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})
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
                """

            conn_thread.execute(
                f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            res_cnt = conn_thread.execute(f"SELECT COUNT(*) FROM read_parquet('{chunk_path.as_posix()}')").fetchone()
            return chunk_id, (int(res_cnt[0]) if res_cnt else 0)
        finally:
            conn_thread.close()

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        stream_view: bool = False
    ) -> None:
        schema_key = f"{theme}_{feature_type}"
        mapping = SpatialIndexingProcessor.SCHEMA_MAPPING.get(schema_key, {"geom": "GEOMETRY", "strategy": "mixed"})
        strategy = mapping["strategy"]
        t0 = time.time()

        cols = self.get_relation_columns(source_expression)
        target_h3_col = f"h3_res{self.active_h3_resolution}"
        if target_h3_col not in cols:
            h3_cands = [c for c in cols if c.startswith("h3_res")]
            target_h3_col = h3_cands[0] if h3_cands else target_h3_col

        if target_h3_col not in cols:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Clipped Entity Store phase.")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        res_valid = self.conn.execute(
            f"SELECT COUNT(*) FROM {source_expression} WHERE {target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0"
        ).fetchone()
        total_rows = int(res_valid[0]) if res_valid else 0
        if total_rows == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Clipped Entity Store phase.")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        max_workers = int(self.config["global.cpu_max_workers"])
        row_group_size = int(self.config["global.parquet_row_group_size"])
        is_main = multiprocessing.current_process().name == "MainProcess"
        num_batches = 1 if (not is_main or total_rows < 200 or max_workers <= 1) else max(1, min(max_workers, math.ceil(total_rows / 200)))

        root_temp_dir, chunks_dir = self.create_temp_workspace(f"clip_chunks_{schema_key}")
        prepped_parquet = root_temp_dir / f"prepped_clip_{schema_key}.parquet"
        self.conn.execute(f"""
            COPY (
                SELECT CAST((row_number() OVER () - 1) % {num_batches} AS INTEGER) AS batch_id, *
                FROM {source_expression} WHERE {target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0
                ORDER BY batch_id
            ) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
        """)
        prepped_expr = f"read_parquet('{prepped_parquet.as_posix()}')"
        batches = [[b] for b in range(num_batches)]

        if num_batches == 1:
            self._process_chunk(
                batches[0], 0, dict(self.config), prepped_expr, chunks_dir,
                strategy, self.h3_resolutions, self.active_h3_resolution, target_h3_col, cols, schema_key
            )
        else:
            logger.info(
                f"       -> Spatial Partitioning [{schema_key}]: Splitting {total_rows} features "
                f"across {num_batches} spawn worker processes (Max CPU Workers: {max_workers})... | {format_dual_docker_telemetry()}"
            )
            self.run_spawn_process_pool(
                self._process_chunk, batches, dict(self.config), prepped_expr, chunks_dir,
                strategy, self.h3_resolutions, self.active_h3_resolution, target_h3_col, cols, schema_key,
                max_workers=num_batches
            )

        if prepped_parquet.exists():
            prepped_parquet.unlink(missing_ok=True)

        h3_select_str = ", ".join([f"h3_res{res}::BIGINT[] AS h3_res{res}" for res in self.h3_resolutions if f"h3_res{res}" in cols])
        view_name = output_table_name if stream_view else f"tmp_view_{output_table_name}"
        select_clause = (
            f"id::VARCHAR AS id, entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell, "
            f"geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme, "
            f"type::VARCHAR AS type, version::INTEGER AS version, misc"
            f"{', ' + h3_select_str if h3_select_str else ''}"
        )
        self.create_chunks_view(view_name, chunks_dir, select_clause=select_clause)

        if not stream_view:
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT * FROM {view_name}")
            self.conn.execute(f"DROP VIEW IF EXISTS {view_name}")
            self.cleanup()

        log_perf("Physical H3 Cell Clipping & Multipart Dump", t0, schema_key, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])