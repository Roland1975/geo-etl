# core/logic_25_build_isochrones.py
# VERSION ID: 31
import json
import ast
import duckdb
import logging
import psutil
import threading
import tempfile
import uuid
import shutil
from pathlib import Path
from typing import List, Dict, Any, Optional

from core.udfs_spatial import (
    adaptive_hull_wkb,
    parse_hull_profile,
    register_core_spatial_udfs
)
from core.udfs_matrix import h3_polyfill_udf, build_valhalla_isochrone_udf
from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

class ValhallaRoutingProcessor:
    """
    [GLOBAL-ARC-23] Anti-OOM Map-Reduce orchestrator.
    Consumes precise mathematical origins from Alias 22 and streams WKB geometries from Valhalla.
    """
    def __init__(
        self, 
        conn: duckdb.DuckDBPyConnection, 
        api_url: str = "http://localhost:8002", 
        smoothing_profiles: Optional[Dict[str, Any]] = None, 
        habitable_roads_classes: Optional[List[str]] = None, 
        segmentize_step_m: float = 5.0, 
        valhalla_timeout_sec: int = 30,
        config: Optional[Dict[str, Any]] = None
    ):
        self.conn = conn
        self.api_url = api_url
        self.smoothing_profiles = smoothing_profiles or {}
        self.valhalla_timeout_sec = valhalla_timeout_sec
        self.config = config if config is not None else {}
        
        self.conn.execute("LOAD spatial;")
        
        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        self._temp_dirs: List[Path] = []
        
        self._register_udfs()

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _update_progress(self, costing: str, contour: int, batch_size: int = 1) -> None:
        with self.lock:
            self.processed_calls += batch_size
            current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
            
            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem
            
            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                if self.processed_calls % interval == 0 or self.processed_calls >= self.total_calls:
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    logger.info(f"   ⏳ [{costing.upper()} - {contour}m] Routing Progress: {self.processed_calls}/{self.total_calls} ({pct:.0f}%) | OS RAM: {current_mem:.1f} MB")

    def _register_udfs(self) -> None:
        register_core_spatial_udfs(self.conn)

        def _safe_create(name: str, func: Any, parameters: list, return_type: Any, **kwargs: Any) -> None:
            try:
                self.conn.create_function(name, func, parameters, return_type, **kwargs)
            except duckdb.NotImplementedException:
                pass

        _safe_create("adaptive_hull_wkb", adaptive_hull_wkb, [bytes, str, float, float], bytes, null_handling="special")
        _safe_create("h3_polyfill_udf", h3_polyfill_udf, [bytes, int], 'BIGINT[]', null_handling="special")

        def _h3_to_parent_udf(h3_index: int, parent_res: int) -> int:
            if h3_index is None: return 0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                p_str = h3.cell_to_parent(h_str, parent_res) if hasattr(h3, 'cell_to_parent') else getattr(h3, 'h3_to_parent')(h_str, parent_res)
                return int(p_str, 16)
            except Exception:
                return 0
                
        _safe_create("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special")

        def _h3_cell_to_lat_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[0] if hasattr(h3, 'cell_to_latlng') else getattr(h3, 'h3_to_geo')(h_str)[0]
            except Exception: return 0.0

        def _h3_cell_to_lng_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[1] if hasattr(h3, 'cell_to_latlng') else getattr(h3, 'h3_to_geo')(h_str)[1]
            except Exception: return 0.0

        _safe_create("h3_cell_to_lat_udf", _h3_cell_to_lat_udf, [int], float, null_handling="special")
        _safe_create("h3_cell_to_lng_udf", _h3_cell_to_lng_udf, [int], float, null_handling="special")

        # Extraction stricte de la concurrence I/O depuis l'INI
        try:
            valhalla_concurrency = int(self.config["alias_25__build_isochrones.valhalla_concurrency"])
        except KeyError:
            valhalla_concurrency = 16

        valhalla_wkb_udf = build_valhalla_isochrone_udf(
            self.api_url, 
            self.smoothing_profiles, 
            self._update_progress, 
            self.valhalla_timeout_sec,
            valhalla_concurrency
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

    def _flush_chunk_to_disk(self, tmp_table: str, chunk_path: Path, idx: int, total_cells: int) -> None:
        try:
            row_group_size = int(self.config["global.parquet_row_group_size"])
        except KeyError:
            raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
            
        self.conn.execute(f"COPY {tmp_table} TO '{chunk_path.as_posix()}' (FORMAT PARQUET, ROW_GROUP_SIZE {row_group_size})")
        current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
        logger.info(f"       -> Flushed {idx+1}/{total_cells} routing macro-cells to disk... | OS RAM: {current_mem:.1f} MB")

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
            class_filter = "list_has_any(infra_types, ['primary', 'secondary', 'tertiary', 'residential'])"
            
        origins_table = f"tmp_origins_master_{output_table_name}"
        
        self.conn.execute(f"""
            CREATE TEMP TABLE {origins_table} AS
            SELECT 
                origin_h3_res10,
                h3_cell_to_lng_udf(centroid_h3_res15) AS lon, 
                h3_cell_to_lat_udf(centroid_h3_res15) AS lat
            FROM {source_expression}
            WHERE {class_filter}
            ORDER BY origin_h3_res10 ASC
        """)
        
        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM {origins_table}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        if self.total_calls == 0:
             contract = ParquetContractValidator.get_coverage_schema_contract(10)
             empty_cols = []
             for col_name, col_type_expected in contract.items():
                 if col_type_expected == 'GEOMETRY' or col_type_expected == "GEOMETRY('OGC:CRS84')":
                     empty_cols.append(f"NULL::GEOMETRY AS {col_name}")
                 elif col_type_expected.endswith('[]'):
                     empty_cols.append(f"[]::{col_type_expected} AS {col_name}")
                 else:
                     empty_cols.append(f"NULL::{col_type_expected} AS {col_name}")
             self.conn.execute(f"CREATE VIEW {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
             return

        temp_dir = Path(tempfile.gettempdir()) / f"valhalla_chunks_{uuid.uuid4().hex[:8]}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(temp_dir)
        
        tmp_accum_table = f"tmp_accum_rout_{uuid.uuid4().hex[:8]}"
        hull_expr = get_hull_sql_expression(self.config, costing, contour, geom_cells_col="geom_cells_3812")
        
        island_key = "alias_25__build_isochrones.island_area_ratio_thresholds"
        try:
            thresholds_raw = self.config[island_key]
            island_thresholds = json.loads(thresholds_raw) if isinstance(thresholds_raw, str) else thresholds_raw
            if not isinstance(island_thresholds, dict): island_thresholds = ast.literal_eval(thresholds_raw)
            island_threshold = float(island_thresholds[costing])
        except Exception:
            raise KeyError(f"[GLOBAL-ARC-25] Invalid or missing '{island_key}'.")

        sql_template = Path("core/sql/step4_routing.sql").read_text(encoding="utf-8")
        
        def _recreate_routing_tmp_table() -> None:
            self.conn.execute(f"DROP TABLE IF EXISTS {tmp_accum_table}")
            self.conn.execute(f"DROP TABLE IF EXISTS tmp_chunk_origins")
            self.conn.execute(f"CREATE TEMP TABLE tmp_chunk_origins AS SELECT * FROM {origins_table} WHERE 1=0")
            
            clean_template = sql_template.strip()
            if clean_template.endswith(";"): clean_template = clean_template[:-1]
            empty_sql = clean_template.format(costing=costing, contour=contour, opts_str=opts_str, hull_expr=hull_expr, island_threshold=island_threshold)
            self.conn.execute(f"CREATE TEMP TABLE {tmp_accum_table} AS {empty_sql} WHERE 1=0")

        _recreate_routing_tmp_table()
        
        macro_cells_query = f"SELECT DISTINCT h3_to_parent_udf(origin_h3_res10, 8) FROM {origins_table}"
        macro_cells = self.conn.execute(macro_cells_query).fetchall()
        total_cells = len(macro_cells)
        
        logger.info(f"       -> Routing Partitioning: Splitting UDF calls across {total_cells} macro-cells (res 8)...")
        
        try:
            flush_interval = int(self.config["alias_25__build_isochrones.macro_cell_flush_interval"])
        except KeyError:
            flush_interval = 50

        for idx, (macro_cell,) in enumerate(macro_cells):
            if macro_cell is None: continue

            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_chunk_origins AS 
                SELECT * FROM {origins_table} 
                WHERE h3_to_parent_udf(origin_h3_res10, 8) = {macro_cell}::BIGINT
            """)
            
            chunk_sql = sql_template.format(
                costing=costing,
                contour=contour,
                opts_str=opts_str,
                hull_expr=hull_expr,
                island_threshold=island_threshold
            )
            self.conn.execute(f"INSERT INTO {tmp_accum_table} {chunk_sql}")
            
            is_last = (idx == total_cells - 1)
            if (idx > 0 and (idx + 1) % flush_interval == 0) or is_last:
                chunk_path = temp_dir / f"flush_rout_{idx}.parquet"
                self._flush_chunk_to_disk(tmp_accum_table, chunk_path, idx, total_cells)
                if not is_last: _recreate_routing_tmp_table()

        logger.info("       -> Registering flushed routing chunks as a virtual VIEW for zero-RAM output...")
        
        contract = ParquetContractValidator.get_coverage_schema_contract(10)
        cast_cols = []
        for col_name, col_type_expected in contract.items():
            if "GEOMETRY" in col_type_expected:
                cast_cols.append(f"{col_name}::GEOMETRY AS {col_name}")
            else:
                cast_cols.append(col_name)
                
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS 
            SELECT {', '.join(cast_cols)} FROM read_parquet('{temp_dir.as_posix()}/*.parquet')
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS {origins_table}")
        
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