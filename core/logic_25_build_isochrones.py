# core/logic_25_build_isochrones.py
# VERSION ID: 42
import json
import ast
import math
import duckdb
import logging
import threading
import tempfile
import uuid
import shutil
import concurrent.futures
from pathlib import Path
from typing import List, Dict, Any

from core.udfs_spatial import (
    adaptive_hull_wkb,
    parse_hull_profile,
    register_core_spatial_udfs
)
from core.udfs_matrix import h3_polyfill_udf, build_valhalla_isochrone_udf
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import get_docker_stats, format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class ValhallaRoutingProcessor:
    """
    [GLOBAL-ARC-47] Pure I/O Valhalla WKB Extractor.
    [GLOBAL-ARC-23] Anti-OOM Map-Reduce orchestrator (128 I/O threads).
    [GLOBAL-ARC-46] Non-blocking Real-Time Docker Socket Telemetry.
    [GLOBAL-ARC-50] Parquet Z-Ordering on (origin_h3_res10, costing, contour).
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        config: Dict[str, Any]
    ):
        self.conn = conn
        self.config = config

        try:
            self.api_url = str(self.config["alias_25__build_isochrones.valhalla_api_url"])
            self.smoothing_profiles = self.config["alias_25__build_isochrones.isochrone_smoothing_profiles"]
            self.valhalla_timeout_sec = int(self.config["alias_25__build_isochrones.valhalla_timeout_sec"])
            self.habitable_roads_classes = self.config["alias_25__build_isochrones.habitable_roads_classes"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement failed during ValhallaRoutingProcessor init: {e}")
            raise e

        self.conn.execute("LOAD spatial;")

        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        self._temp_dirs: List[Path] = []

        self._register_udfs(self.conn)

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _update_progress(self, costing: str, contour: int, batch_size: int = 1) -> None:
        with self.lock:
            self.processed_calls += batch_size
            geo_stats = get_docker_stats("geo-etl")
            current_mem = float(geo_stats["ram_mb"])

            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem

            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                if self.processed_calls % interval == 0 or self.processed_calls >= self.total_calls:
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    telemetry_str = format_dual_docker_telemetry()
                    logger.info(
                        f"   ⏳ [{costing.upper()} - {contour}m] Routing Progress: "
                        f"{self.processed_calls}/{self.total_calls} ({pct:.0f}%) | {telemetry_str}"
                    )

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

        def _safe_create(name: str, func: Any, parameters: list, return_type: Any, **kwargs: Any) -> None:
            try:
                target_conn.create_function(name, func, parameters, return_type, **kwargs)
            except duckdb.NotImplementedException:
                pass

        _safe_create("adaptive_hull_wkb", adaptive_hull_wkb, [bytes, str, float, float], bytes, null_handling="special")
        _safe_create("h3_polyfill_udf", h3_polyfill_udf, [bytes, int], 'BIGINT[]', null_handling="special")

        def _h3_to_parent_udf(h3_index: int, parent_res: int) -> int:
            if h3_index is None:
                return 0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                p_str = (
                    h3.cell_to_parent(h_str, parent_res)
                    if hasattr(h3, 'cell_to_parent')
                    else getattr(h3, 'h3_to_parent')(h_str, parent_res)
                )
                return int(p_str, 16)
            except Exception:
                return 0

        _safe_create("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special")

        def _h3_cell_to_lat_udf(h3_index: int) -> float:
            if h3_index is None:
                return 0.0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                return (
                    h3.cell_to_latlng(h_str)[0]
                    if hasattr(h3, 'cell_to_latlng')
                    else getattr(h3, 'h3_to_geo')(h_str)[0]
                )
            except Exception:
                return 0.0

        def _h3_cell_to_lng_udf(h3_index: int) -> float:
            if h3_index is None:
                return 0.0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                return (
                    h3.cell_to_latlng(h_str)[1]
                    if hasattr(h3, 'cell_to_latlng')
                    else getattr(h3, 'h3_to_geo')(h_str)[1]
                )
            except Exception:
                return 0.0

        _safe_create("h3_cell_to_lat_udf", _h3_cell_to_lat_udf, [int], float, null_handling="special")
        _safe_create("h3_cell_to_lng_udf", _h3_cell_to_lng_udf, [int], float, null_handling="special")

        valhalla_wkb_udf = build_valhalla_isochrone_udf(
            self.api_url,
            self.smoothing_profiles,
            self._update_progress,
            self.valhalla_timeout_sec
        )

        _safe_create(
            "valhalla_isochrone_wkb_udf",
            valhalla_wkb_udf,
            [float, float, str, int, str],
            bytes,
            type="arrow",
            side_effects=True,
            null_handling="special"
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
        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(self.config, context_id=f"valhalla_worker_{chunk_id}")

        try:
            conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")
            self._register_udfs(conn_thread)

            try:
                row_group_size = int(self.config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = temp_dir / f"chunk_{chunk_id}.parquet"

            conn_thread.execute(f"""
                CREATE TEMP TABLE tmp_chunk_origins AS
                SELECT origin_h3_res10, lon, lat FROM {origins_expr}
                WHERE macro_cell_res8 IN ({cells_str})
                ORDER BY origin_h3_res10 ASC
            """)

            chunk_sql = sql_template.format(
                costing=costing,
                contour=contour,
                opts_str=opts_str,
                island_threshold=island_threshold
            )

            sql = (
                f"COPY ({chunk_sql}) TO '{chunk_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            conn_thread.execute(sql)

            telemetry_str = format_dual_docker_telemetry()
            logger.info(f"       -> [Worker {chunk_id}] Flushed {len(batch_cells)} macro-cells to disk... | {telemetry_str}")

        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Valhalla Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_isochrones(self, source_expression: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        try:
            costing = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in routing profile. Missing key: {e}")
            raise

        opts = {k: v for k, v in profile.items() if k not in ["mode", "contour", "target_res", "origin_res"]}
        opts_str = json.dumps(opts, separators=(',', ':')).replace("'", "''") if opts else ""

        if costing == "transit":
            class_filter = "list_contains(infra_types, 'transit_2') OR list_contains(infra_types, 'transit_3')"
        else:
            classes_sql = ", ".join([f"'{c}'" for c in self.habitable_roads_classes])
            class_filter = f"list_has_any(infra_types, [{classes_sql}])"

        origins_table = f"tmp_origins_master_{output_table_name}"

        self.conn.execute(f"""
            CREATE TEMP TABLE {origins_table} AS
            SELECT
                origin_h3_res10,
                h3_to_parent_udf(origin_h3_res10, 8)::BIGINT AS macro_cell_res8,
                h3_cell_to_lng_udf(centroid_h3_res15) AS lon,
                h3_cell_to_lat_udf(centroid_h3_res15) AS lat
            FROM {source_expression}
            WHERE {class_filter}
            ORDER BY origin_h3_res10 ASC
        """)

        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM {origins_table}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        contract = ParquetContractValidator.get_raw_isochrone_schema_contract()
        if self.total_calls == 0:
            empty_cols = []
            for col_name, col_type_expected in contract.items():
                if "GEOMETRY" in col_type_expected:
                    empty_cols.append(f"NULL::GEOMETRY AS {col_name}")
                elif col_type_expected.endswith('[]'):
                    empty_cols.append(f"[]::{col_type_expected} AS {col_name}")
                else:
                    empty_cols.append(f"NULL::{col_type_expected} AS {col_name}")
            self.conn.execute(f"CREATE VIEW {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
            self.conn.execute(f"DROP TABLE IF EXISTS {origins_table}")
            return

        root_temp_dir = Path(tempfile.gettempdir()) / f"valhalla_chunks_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)

        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        origins_parquet = root_temp_dir / "filtered_origins.parquet"
        self.conn.execute(f"COPY (SELECT * FROM {origins_table}) TO '{origins_parquet.as_posix()}' (FORMAT PARQUET)")
        origins_expr = f"read_parquet('{origins_parquet.as_posix()}')"

        island_key = "alias_25__build_isochrones.island_area_ratio_thresholds"
        try:
            thresholds_raw = self.config[island_key]
            island_thresholds = json.loads(thresholds_raw) if isinstance(thresholds_raw, str) else thresholds_raw
            if not isinstance(island_thresholds, dict):
                island_thresholds = ast.literal_eval(thresholds_raw)
            island_threshold = float(island_thresholds[costing])
        except Exception:
            raise KeyError(f"[GLOBAL-ARC-25] Invalid or missing '{island_key}'.")

        sql_template = Path("core/sql/step4_routing.sql").read_text(encoding="utf-8")
        clean_template = sql_template.strip()
        if clean_template.endswith(";"):
            clean_template = clean_template[:-1]

        macro_cells_query = f"SELECT DISTINCT macro_cell_res8 FROM {origins_table} WHERE macro_cell_res8 IS NOT NULL ORDER BY macro_cell_res8 ASC"
        macro_cells = [r[0] for r in self.conn.execute(macro_cells_query).fetchall() if r[0] is not None]
        self.conn.execute(f"DROP TABLE IF EXISTS {origins_table}")

        try:
            max_batch_limit = int(self.config["global.spatial_batch_size_io"])
            max_workers = int(self.config["global.io_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit hardware constraint for execution: {e}")
            raise e

        dynamic_batch_size = max(1, min(math.ceil(len(macro_cells) / max_workers), max_batch_limit))
        batches = [macro_cells[i:i + dynamic_batch_size] for i in range(0, len(macro_cells), dynamic_batch_size)]

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"       -> Spatial Partitioning: Splitting routing across {len(macro_cells)} macro-cells "
            f"into {len(batches)} batches of {dynamic_batch_size} (Max Threads: {max_workers})... | {telemetry_str}"
        )

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(
                    self._process_chunk,
                    batch,
                    chunk_id,
                    origins_expr,
                    chunks_dir,
                    costing,
                    contour,
                    opts_str,
                    island_threshold,
                    clean_template
                )
                futures_map[future] = chunk_id

            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning("🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        if origins_parquet.exists():
            origins_parquet.unlink(missing_ok=True)

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Z-Ordering [GLOBAL-ARC-50]...")

        cast_cols = []
        for col_name, col_type_expected in contract.items():
            if "GEOMETRY" in col_type_expected:
                cast_cols.append(f"{col_name}::GEOMETRY AS {col_name}")
            else:
                cast_cols.append(col_name)

        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS
            SELECT {', '.join(cast_cols)}
            FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet')
            ORDER BY origin_h3_res10, costing, contour
        """)


def get_hull_sql_expression(
    config: Dict[str, Any],
    mode: str,
    contour: int,
    geom_cells_col: str = "geom_cells_3812"
) -> str:
    profile = parse_hull_profile(config, mode, contour)
    method = str(profile["method"]).lower()

    if method == "concave":
        ratio = float(profile["ratio"])
        tolerance = float(profile["tolerance"])
        return f"ST_GeomFromWKB(adaptive_hull_wkb(ST_AsWKB({geom_cells_col}), 'concave', {ratio}, {tolerance}))"
    elif method == "convex":
        return f"ST_ConvexHull({geom_cells_col})"
    else:
        raise ValueError(f"[GLOBAL-ARC-25] Unknown hull method '{method}'.")