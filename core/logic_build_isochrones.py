# core/logic_build_isochrones.py
# VERSION ID: 49

import json
import ast
import duckdb
import logging
import threading
from pathlib import Path
from typing import List, Dict, Any, Optional

from core.base_processor import BaseMapReduceProcessor
from core.udfs_spatial import (
    adaptive_hull_wkb,
    parse_hull_profile
)
from core.udfs_morpho_hull import get_hull_sql_expression
from core.udfs_matrix import h3_polyfill_udf, build_valhalla_isochrone_udf
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import get_docker_stats, format_dual_docker_telemetry

logger = logging.getLogger(__name__)

__all__ = ["ValhallaRoutingProcessor", "get_hull_sql_expression", "parse_hull_profile"]


class ValhallaRoutingProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-47] & [GLOBAL-ARC-31] Pure I/O Valhalla WKB Extractor inheriting BaseMapReduceProcessor.
    [GLOBAL-ARC-23] Anti-OOM Map-Reduce orchestrator (128 I/O threads).
    [GLOBAL-ARC-46] Non-blocking Real-Time Docker Socket Telemetry.
    [GLOBAL-ARC-50] Parquet Z-Ordering on (origin_h3_cell, costing, contour).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]) -> None:
        try:
            self.api_url = str(config["build_isochrones.valhalla_api_url"])
            self.smoothing_profiles = config["build_isochrones.isochrone_smoothing_profiles"]
            self.valhalla_timeout_sec = int(config["build_isochrones.valhalla_timeout_sec"])
            self.habitable_roads_classes = config["build_isochrones.habitable_roads_classes"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement failed during ValhallaRoutingProcessor init: {e}")
            raise e

        if "global.transit_reference_date" in config and "global.transit_reference_time" in config:
            ref_d = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
            ref_t = str(config["global.transit_reference_time"]).strip().strip('"').strip("'")
            self.transit_date_time: Optional[str] = f"{ref_d}T{ref_t}"
        else:
            self.transit_date_time = None

        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        super().__init__(conn, config=config, load_spatial=True)

    def _update_progress(self, costing: str, contour: int, batch_size: int = 1) -> None:
        with self.lock:
            prev_calls = self.processed_calls
            self.processed_calls += batch_size
            current_mem = float(get_docker_stats("geo-etl")["ram_mb"])
            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem
            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                crossed_step = (self.processed_calls // interval) > (prev_calls // interval)
                reached_end = (self.processed_calls >= self.total_calls and prev_calls < self.total_calls)
                if crossed_step or reached_end:
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    logger.info(
                        f"   ⏳ [{costing.upper()} - {contour}m] Routing Progress: "
                        f"{self.processed_calls}/{self.total_calls} ({pct:.0f}%) | {format_dual_docker_telemetry()}"
                    )

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        super()._register_udfs(target_conn)

        def _safe_create(name: str, func: Any, parameters: list, return_type: Any, **kwargs: Any) -> None:
            try:
                target_conn.create_function(name, func, parameters, return_type, **kwargs)
            except duckdb.NotImplementedException:
                pass

        _safe_create("adaptive_hull_wkb", adaptive_hull_wkb, [bytes, str, float, float], bytes, null_handling="special")
        _safe_create("h3_polyfill_udf", h3_polyfill_udf, [bytes, int], "BIGINT[]", null_handling="special")

        valhalla_wkb_udf = build_valhalla_isochrone_udf(
            self.api_url,
            self.smoothing_profiles,
            self._update_progress,
            self.valhalla_timeout_sec,
            transit_date_time=self.transit_date_time
        )
        _safe_create(
            "valhalla_isochrone_wkb_udf", valhalla_wkb_udf, [float, float, str, int, str],
            bytes, type="arrow", side_effects=True, null_handling="special"
        )

    def _process_chunk(
        self,
        batch_cells: List[int],
        chunk_id: int,
        origins_expr: str,
        temp_dir: Path,
        costing: str,
        contour: int,
        opts_str: str,
        island_threshold: float,
        sql_template: str
    ) -> None:
        conn_thread, row_group_size = self.init_worker_connection(
            self.config,
            context_id=f"valhalla_worker_{chunk_id}",
            throttle_pyarrow=False,
            load_spatial=True,
            register_udfs=False
        )
        try:
            self._register_udfs(conn_thread)
            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = temp_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute(f"""
                CREATE TEMP TABLE tmp_chunk_origins AS
                SELECT origin_h3_cell, lon, lat FROM {origins_expr}
                WHERE macro_cell_res8 IN ({cells_str})
                ORDER BY origin_h3_cell ASC
            """)
            chunk_sql = sql_template.format(costing=costing, contour=contour, opts_str=opts_str, island_threshold=island_threshold)
            conn_thread.execute(
                f"COPY ({chunk_sql}) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            logger.info(f"       -> [Worker {chunk_id}] Flushed {len(batch_cells)} macro-cells to disk... | {format_dual_docker_telemetry()}")
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Valhalla Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_isochrones(self, source_expression: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        try:
            costing, contour = str(profile["mode"]), int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in routing profile. Missing key: {e}")
            raise

        opts = {k: v for k, v in profile.items() if k not in ["mode", "contour", "target_res", "origin_res"]}
        opts_str = json.dumps(opts, separators=(",", ":")).replace("'", "''") if opts else ""

        if costing == "transit":
            eligible_transit = list(self.habitable_roads_classes) + [
                "transit_0", "transit_1", "transit_2", "transit_3", "transit_route"
            ]
            classes_sql = ", ".join([f"'{c}'" for c in eligible_transit])
            class_filter = f"list_has_any(infra_types, [{classes_sql}])"
        else:
            classes_sql = ", ".join([f"'{c}'" for c in self.habitable_roads_classes])
            class_filter = f"list_has_any(infra_types, [{classes_sql}])"

        desc_cols = [
            str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
        ]
        orig_col = "origin_h3_cell" if "origin_h3_cell" in desc_cols else desc_cols[0]
        anchor_col = "origin_anchor_h3_cell" if "origin_anchor_h3_cell" in desc_cols else desc_cols[1]

        origins_table = f"tmp_origins_master_{output_table_name}"
        self.conn.execute(f"""
            CREATE TEMP TABLE {origins_table} AS
            SELECT
                {orig_col}::BIGINT AS origin_h3_cell,
                h3_to_parent_udf({orig_col}, 8)::BIGINT AS macro_cell_res8,
                h3_cell_to_lng_udf({anchor_col}) AS lon,
                h3_cell_to_lat_udf({anchor_col}) AS lat
            FROM {source_expression}
            WHERE {class_filter}
            ORDER BY origin_h3_cell ASC
        """)

        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM {origins_table}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        contract = ParquetContractValidator.get_raw_isochrone_schema_contract()
        if self.total_calls == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=True)
            self.conn.execute(f"DROP TABLE IF EXISTS {origins_table}")
            return

        root_temp_dir, chunks_dir = self.create_temp_workspace("valhalla_chunks")
        origins_parquet = root_temp_dir / "filtered_origins.parquet"
        self.conn.execute(f"COPY (SELECT * FROM {origins_table}) TO '{origins_parquet.as_posix()}' (FORMAT PARQUET)")
        origins_expr = f"read_parquet('{origins_parquet.as_posix()}')"

        island_key = "build_isochrones.island_area_ratio_thresholds"
        try:
            raw_th = self.config[island_key]
            th_dict = json.loads(raw_th) if isinstance(raw_th, str) else raw_th
            if not isinstance(th_dict, dict):
                th_dict = ast.literal_eval(raw_th)
            island_threshold = float(th_dict[costing])
        except Exception:
            raise KeyError(f"[GLOBAL-ARC-25] Invalid or missing '{island_key}'.")

        clean_template = Path("core/sql/build_isochrones_routing.sql").read_text(encoding="utf-8").strip().rstrip(";")
        macro_cells = [
            r[0] for r in self.conn.execute(
                f"SELECT DISTINCT macro_cell_res8 FROM {origins_table} WHERE macro_cell_res8 IS NOT NULL ORDER BY macro_cell_res8 ASC"
            ).fetchall() if r[0] is not None
        ]
        self.conn.execute(f"DROP TABLE IF EXISTS {origins_table}")

        batches, max_workers = self.compute_batches(macro_cells, is_io_bound=True, use_batch_limit=True)
        logger.info(
            f"       -> Spatial Partitioning: Splitting routing across {len(macro_cells)} macro-cells "
            f"into {len(batches)} batches (Max Threads: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        self.run_thread_pool(
            self._process_chunk, batches, origins_expr, chunks_dir,
            costing, contour, opts_str, island_threshold, clean_template, max_workers=max_workers
        )

        if origins_parquet.exists():
            origins_parquet.unlink(missing_ok=True)

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Z-Ordering [GLOBAL-ARC-50]...")
        cast_cols = [f"{c}::GEOMETRY('EPSG:3812') AS {c}" if "GEOMETRY" in t else c for c, t in contract.items()]
        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            select_clause=", ".join(cast_cols),
            order_by="origin_h3_cell, costing, contour"
        )