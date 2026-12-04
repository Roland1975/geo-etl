# core/logic_build_entity_clipped_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_parquet_contracts import validate_metric_crs
from core.base_processor import BaseMapReduceProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.mixins.base_mapreduce import BatchSpillMapReduceMixin
from core.mixins.build_entity_clipped_store import ClippedStoreAuditMixin, ClipWorkerMixin
from core.udfs.udfs_geom_wkb import _extract_multipart_arrow_udf, _extract_multipart_wkb_list
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)

__all__ = ["EntityClippedStoreProcessor", "_extract_multipart_wkb_list", "_extract_multipart_arrow_udf"]


class EntityClippedStoreProcessor(
    ClippedStoreAuditMixin, ClipWorkerMixin, BatchSpillMapReduceMixin, BaseMapReduceProcessor
):
    """[GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-23], [GLOBAL-ARC-31], [GLOBAL-ARC-37], [GLOBAL-ARC-42], [GLOBAL-ARC-43], [GLOBAL-ARC-44] & [GLOBAL-ARC-48] Physical H3 Clipping."""

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, h3_resolutions: Optional[List[int]] = None,
        active_h3_resolution: Optional[int] = None, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.h3_resolutions: List[int] = list(h3_resolutions) if h3_resolutions is not None else [int(r) for r in self.config["global.h3_resolutions"]]
        self.active_h3_resolution: int = int(active_h3_resolution) if active_h3_resolution is not None else int(self.config["global.active_h3_resolution"])

    def _create_empty_output(self, source_expression: str, output_table_name: str, stream_view: bool = False) -> None:
        h3_sql = ", ".join([f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions])
        rel_kw = "VIEW" if stream_view else "TABLE"
        self.conn.execute(f"CREATE {rel_kw} {output_table_name} AS SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, 0::BIGINT AS h3_cell, NULL::GEOMETRY('{self.metric_crs}') AS geometry, theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, FALSE::BOOLEAN AS has_name, misc, {h3_sql} FROM {source_expression} WHERE 1=0")

    @staticmethod
    def _process_chunk(
        batch_ids: List[int], chunk_id: int, config: Dict[str, Any], prepped_expr: str, chunks_dir: Path,
        strategy: str, h3_resolutions: List[int], active_h3_resolution: int, target_h3_col: str, cols: List[str], schema_key: str
    ) -> Tuple[int, int]:
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"clip_worker_{schema_key}_{chunk_id}", throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        try:
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            p7_min_cells = int(config["build_entity_clipped_store.p7_preclip_min_cells"])
            crs = validate_metric_crs(str(config["global.metric_crs"]))
            select_sql = ClipWorkerMixin.build_clip_chunk_sql(
                batch_ids, prepped_expr, strategy, h3_resolutions, active_h3_resolution,
                target_h3_col, cols, p7_preclip_min_cells=p7_min_cells, metric_crs=crs,
            )
            conn_thread.execute(f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
            return chunk_id, 0
        finally:
            conn_thread.close()

    def process_feature(
        self, source_expression: str, output_table_name: str, theme: str, feature_type: str, stream_view: bool = False
    ) -> None:
        schema_key, t0 = f"{theme}_{feature_type}", time.time()
        clip_cfg = self.get_clipped_cfg()
        if schema_key not in clip_cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Schema '{schema_key}' missing from build_entity_store_cfg.csv")
        row_cfg = clip_cfg[schema_key]
        exp_geom = row_cfg["expected_multi_geom"]
        strategy = SpatialIndexingProcessor.resolve_strategy_code(row_cfg["h3_index_strategy"])
        cols = self.get_relation_columns(source_expression)
        act_col = f"h3_res{self.active_h3_resolution}"
        target_h3_col = act_col if act_col in cols else next((c for c in cols if c.startswith("h3_res")), act_col)
        if target_h3_col not in cols:
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        where_valid = f"{target_h3_col} IS NOT NULL AND len({target_h3_col}) > 0"
        res_valid = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression} WHERE {where_valid}").fetchone()
        total_rows = int(res_valid[0]) if res_valid else 0
        if total_rows == 0:
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        if strategy == "point":
            select_sql = self.build_clip_chunk_sql(
                [], source_expression, strategy, self.h3_resolutions, self.active_h3_resolution,
                target_h3_col, cols, p7_preclip_min_cells=0, metric_crs=self.metric_crs,
            )
            rel_kw = "VIEW" if stream_view else "TABLE"
            self.conn.execute(f"CREATE OR REPLACE {rel_kw} {output_table_name} AS {select_sql}")
            log_perf("Physical H3 Cell Clipping & Multipart Dump", t0, schema_key, conn=self.conn)
            enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", exp_geom)
            return

        lpt_waves = int(self.config["build_entity_clipped_store.lpt_waves_per_worker"])
        lpt_order = (
            f"len({target_h3_col}) DESC, id ASC"
            if (strategy != "point" and "id" in cols)
            else (f"len({target_h3_col}) DESC" if strategy != "point" else "")
        )
        prepped_pq, chunks_dir, prepped_expr, batches, num_batches = self.prepare_batch_spill_parquet(
            source_expression, f"clip_chunks_{schema_key}", f"prepped_clip_{schema_key}.parquet",
            total_rows, lpt_waves, where_clause=where_valid, order_by_expr=lpt_order,
        )
        try:
            if num_batches == 1:
                self._process_chunk(batches[0], 0, dict(self.config), prepped_expr, chunks_dir, strategy, self.h3_resolutions, self.active_h3_resolution, target_h3_col, cols, schema_key)
            else:
                pool_workers = min(num_batches, int(self.config["global.cpu_max_workers"]))
                logger.info(f"       -> Spatial Partitioning [{schema_key}]: {total_rows} features across {num_batches} LPT micro-batches ({pool_workers} workers)...")
                self.run_spawn_process_pool(self._process_chunk, batches, dict(self.config), prepped_expr, chunks_dir, strategy, self.h3_resolutions, self.active_h3_resolution, target_h3_col, cols, schema_key, max_workers=pool_workers)
        finally:
            prepped_pq.unlink(missing_ok=True)

        h3_select_str = ", ".join([f"h3_res{res}::BIGINT[] AS h3_res{res}" for res in self.h3_resolutions if f"h3_res{res}" in cols])
        view_name = output_table_name if stream_view else f"tmp_view_{output_table_name}"
        self.create_chunks_view(view_name, chunks_dir, select_clause=f"id::VARCHAR AS id, entity_id::VARCHAR AS entity_id, h3_cell::BIGINT AS h3_cell, geometry::GEOMETRY('{self.metric_crs}') AS geometry, theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, has_name::BOOLEAN AS has_name, misc{', ' + h3_select_str if h3_select_str else ''}")
        if not stream_view:
            try:
                self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT * FROM {view_name}")
                self.conn.execute(f"DROP VIEW IF EXISTS {view_name}")
            finally:
                self.cleanup()
        log_perf("Physical H3 Cell Clipping & Multipart Dump", t0, schema_key, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", exp_geom)
