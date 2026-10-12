# core/logic_25_build_isochrones.py
# VERSION ID: 29
import json
import ast
import duckdb
import logging
import psutil
import threading
import h3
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
from core.utils_assertions import enforce_strict_multipart_geometry
from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

class ValhallaRoutingProcessor:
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
        self.habitable_roads_classes = habitable_roads_classes or ['primary', 'secondary', 'tertiary', 'residential']
        self.segmentize_step_m = segmentize_step_m
        self.valhalla_timeout_sec = valhalla_timeout_sec
        
        if config is not None:
            self.config = config
        else:
            from config.settings import CONFIG
            self.config = CONFIG
        
        self.conn.execute("LOAD spatial;")
        
        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        self._temp_dirs: List[Path] = []
        
        self._register_udfs()

    def cleanup(self) -> None:
        """Removes temporary parquet chunks from disk after execution."""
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
                h_str = hex(h3_index)[2:]
                p_str = h3.cell_to_parent(h_str, parent_res) if hasattr(h3, 'cell_to_parent') else getattr(h3, 'h3_to_parent')(h_str, parent_res)
                return int(p_str, 16)
            except Exception:
                return 0
                
        _safe_create("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special")

        def _h3_cell_to_lat_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[0] if hasattr(h3, 'cell_to_latlng') else getattr(h3, 'h3_to_geo')(h_str)[0]
            except Exception: return 0.0

        def _h3_cell_to_lng_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[1] if hasattr(h3, 'cell_to_latlng') else getattr(h3, 'h3_to_geo')(h_str)[1]
            except Exception: return 0.0

        _safe_create("h3_cell_to_lat_udf", _h3_cell_to_lat_udf, [int], float, null_handling="special")
        _safe_create("h3_cell_to_lng_udf", _h3_cell_to_lng_udf, [int], float, null_handling="special")

        valhalla_arrow_udf = build_valhalla_isochrone_udf(self.api_url, self.smoothing_profiles, self._update_progress, self.valhalla_timeout_sec)
        _safe_create(
            "valhalla_isochrone_geojson_udf", 
            valhalla_arrow_udf, 
            [float, float, str, int, str], 
            str,
            type="arrow",
            side_effects=True,
            null_handling="special"
        )

    def _densify_partition(self, macro_cell: int, partition_col: str, source_expression: str, class_filter: str, geom_expr: str, origin_res: int, tmp_table: str) -> None:
        # [GLOBAL-ARC-40] Bulletproof point extraction with ::GEOMETRY casting
        chunk_sql = f"""
            WITH segments AS (
                SELECT {geom_expr} AS geom 
                FROM {source_expression} 
                WHERE list_contains({partition_col}, {macro_cell}::BIGINT) AND {class_filter}
            ),
            densified AS (
                SELECT ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geom), {self.segmentize_step_m}))::GEOMETRY AS geom 
                FROM segments
            ),
            points AS (
                SELECT ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom))))::GEOMETRY, 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84 
                FROM densified
            ),
            h3_mapped AS (
                SELECT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {origin_res}) AS origin_h3
                FROM points 
                WHERE pt_wgs84 IS NOT NULL
            ),
            distinct_origins AS (
                SELECT DISTINCT origin_h3
                FROM h3_mapped
                WHERE origin_h3 IS NOT NULL
            )
            INSERT INTO {tmp_table}
            SELECT 
                origin_h3, 
                h3_cell_to_lng_udf(origin_h3) AS lon, 
                h3_cell_to_lat_udf(origin_h3) AS lat
            FROM distinct_origins
        """
        self.conn.execute(chunk_sql)

    def _densify_monolithic(self, source_expression: str, class_filter: str, geom_expr: str, origin_res: int, tmp_table: str) -> None:
        chunk_sql = f"""
            WITH segments AS (
                SELECT {geom_expr} AS geom 
                FROM {source_expression} 
                WHERE {class_filter}
            ),
            densified AS (
                SELECT ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geom), {self.segmentize_step_m}))::GEOMETRY AS geom 
                FROM segments
            ),
            points AS (
                SELECT ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom))))::GEOMETRY, 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84 
                FROM densified
            ),
            h3_mapped AS (
                SELECT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {origin_res}) AS origin_h3
                FROM points 
                WHERE pt_wgs84 IS NOT NULL
            ),
            distinct_origins AS (
                SELECT DISTINCT origin_h3
                FROM h3_mapped
                WHERE origin_h3 IS NOT NULL
            )
            INSERT INTO {tmp_table}
            SELECT 
                origin_h3, 
                h3_cell_to_lng_udf(origin_h3) AS lon, 
                h3_cell_to_lat_udf(origin_h3) AS lat
            FROM distinct_origins
        """
        self.conn.execute(chunk_sql)

    def _flush_chunk_to_disk(self, tmp_table: str, chunk_path: Path, idx: int, total_cells: int) -> None:
        try:
            row_group_size = int(self.config["global.parquet_row_group_size"])
        except KeyError:
            raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
            
        self.conn.execute(f"COPY {tmp_table} TO '{chunk_path.as_posix()}' (FORMAT PARQUET, ROW_GROUP_SIZE {row_group_size})")
        
        current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
        db_mem_str = ""
        try:
            mem_res = self.conn.execute("SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2").fetchall()
            if mem_res:
                details = [f"{tag}: {m_bytes / (1024*1024):.1f}MB" for tag, m_bytes in mem_res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass
        
        logger.info(f"       -> Flushed {idx+1}/{total_cells} routing macro-cells to disk... | OS RAM: {current_mem:.1f} MB{db_mem_str}")

    def process_isochrones(self, source_expression: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        try:
            costing = str(profile["mode"])
            contour = int(profile["contour"])
            target_res = int(profile["target_res"])
            origin_res = int(profile["origin_res"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in routing profile. Missing key: {e}")
            raise
        
        opts = {k: v for k, v in profile.items() if k not in ["mode", "contour", "target_res", "origin_res"]}
        # [REG-VAL-05] Sécurisation de la stringification JSON pour l'injection SQL : on remplace les ' par '' pour échapper
        opts_str = json.dumps(opts, separators=(',', ':')).replace("'", "''") if opts else ""
            
        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            columns = {str(row[0]): str(row[1]).upper() for row in desc_info}
            col_type = columns.get("geometry", "GEOMETRY")
        except duckdb.BinderException:
            logger.warning(f"Table missing in {source_expression}. Skipping Routing execution.")
            contract = ParquetContractValidator.get_coverage_schema_contract(target_res)
            empty_cols = []
            for col_name, col_type_expected in contract.items():
                if col_type_expected == 'GEOMETRY' or col_type_expected == "GEOMETRY('OGC:CRS84')":
                    empty_cols.append(f"NULL::GEOMETRY AS {col_name}")
                elif col_type_expected.endswith('[]'):
                    empty_cols.append(f"[]::{col_type_expected} AS {col_name}")
                else:
                    empty_cols.append(f"NULL::{col_type_expected} AS {col_name}")
            
            empty_sql = ", ".join(empty_cols)
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT {empty_sql} WHERE 1=0")
            return
            
        geom_expr = "ST_GeomFromWKB(geometry)::GEOMETRY" if "BLOB" in col_type else "geometry::GEOMETRY"
        roads_sql = ", ".join([f"'{r}'" for r in self.habitable_roads_classes])
        
        if costing == "transit":
            class_filter = "1=1"
        else:
            try:
                self.conn.execute(f"SELECT misc['class'] FROM {source_expression} LIMIT 1")
                class_filter = f"misc['class'] IN ({roads_sql})"
            except duckdb.BinderException:
                class_filter = "1=0"
        
        target_h3_col = f"h3_res{origin_res}"
        has_origin_res = target_h3_col in columns
        
        origins_table = f"tmp_origins_master_{output_table_name}"

        if has_origin_res:
            logger.info(f"   [REG-VAL-04] Origin Res {origin_res} detected. Using Fast Tabular Mode (Mathematical Centroids).")
            self.conn.execute(f"""
                CREATE TEMP TABLE {origins_table} AS
                WITH segments AS (
                    SELECT unnest({target_h3_col}) AS origin_h3
                    FROM {source_expression}
                    WHERE {class_filter}
                ),
                origins AS (
                    SELECT DISTINCT origin_h3
                    FROM segments
                    WHERE origin_h3 IS NOT NULL
                )
                SELECT 
                    origin_h3,
                    h3_cell_to_lng_udf(origin_h3) AS lon, 
                    h3_cell_to_lat_udf(origin_h3) AS lat
                FROM origins
                WHERE origin_h3 IS NOT NULL
                ORDER BY origin_h3 ASC
            """)
        else:
            partition_col: Optional[str] = "h3_res9"
            if partition_col not in columns:
                h3_cols = [c for c in columns if c.startswith("h3_res")]
                partition_col = h3_cols[0] if h3_cols else None
                
            logger.info(f"   [REG-VAL-04] Origin Res {origin_res} missing. Using Dynamic Geometric Mode (Densification via H3 Spatial Partitioning).")
            
            tmp_raw = f"tmp_raw_origins_{output_table_name}"
            self.conn.execute(f"CREATE TEMP TABLE {tmp_raw} (origin_h3 BIGINT, lon DOUBLE, lat DOUBLE)")
            
            if partition_col:
                macro_cells_query = f"SELECT DISTINCT unnest({partition_col}) FROM {source_expression} WHERE {class_filter}"
                macro_cells = self.conn.execute(macro_cells_query).fetchall()
                for idx, (macro_cell,) in enumerate(macro_cells):
                    if macro_cell is None: continue
                    self._densify_partition(macro_cell, partition_col, source_expression, class_filter, geom_expr, origin_res, tmp_raw)
            else:
                self._densify_monolithic(source_expression, class_filter, geom_expr, origin_res, tmp_raw)
                
            self.conn.execute(f"""
                CREATE TEMP TABLE {origins_table} AS
                SELECT origin_h3, FIRST(lon) AS lon, FIRST(lat) AS lat
                FROM {tmp_raw}
                GROUP BY origin_h3
                ORDER BY origin_h3 ASC
            """)
            self.conn.execute(f"DROP TABLE {tmp_raw}")

        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM {origins_table}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        if self.total_calls == 0:
             contract = ParquetContractValidator.get_coverage_schema_contract(target_res)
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

        sql_template = Path("core/sql/step4_macro.sql").read_text(encoding="utf-8") if target_res == 9 else Path("core/sql/step4_micro.sql").read_text(encoding="utf-8")
        
        sql_template = sql_template.replace("tmp_valhalla_inputs_{output_table_name}", "{output_table_name}")
        
        def _recreate_routing_tmp_table() -> None:
            self.conn.execute(f"DROP TABLE IF EXISTS {tmp_accum_table}")
            self.conn.execute(f"DROP TABLE IF EXISTS tmp_chunk_origins")
            self.conn.execute(f"CREATE TEMP TABLE tmp_chunk_origins AS SELECT * FROM {origins_table} WHERE 1=0")
            
            clean_template = sql_template.strip()
            if clean_template.endswith(";"):
                clean_template = clean_template[:-1]
                
            empty_sql = clean_template.format(costing=costing, contour=contour, opts_str=opts_str, output_table_name="tmp_chunk_origins", hull_expr=hull_expr, island_threshold=island_threshold)
            self.conn.execute(f"CREATE TEMP TABLE {tmp_accum_table} AS {empty_sql} WHERE 1=0")

        _recreate_routing_tmp_table()
        
        macro_cells_query = f"SELECT DISTINCT h3_to_parent_udf(origin_h3, 9) FROM {origins_table}"
        macro_cells = self.conn.execute(macro_cells_query).fetchall()
        total_cells = len(macro_cells)
        
        logger.info(f"       -> Routing Partitioning: Splitting UDF calls across {total_cells} macro-cells (res 9)...")
        
        try:
            flush_interval = int(self.config["alias_25__build_isochrones.macro_cell_flush_interval"])
        except KeyError:
            flush_interval = 50

        for idx, (macro_cell,) in enumerate(macro_cells):
            if macro_cell is None: continue

            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_chunk_origins AS 
                SELECT * FROM {origins_table} 
                WHERE h3_to_parent_udf(origin_h3, 9) = {macro_cell}::BIGINT
            """)
            
            chunk_sql = sql_template.format(
                costing=costing,
                contour=contour,
                opts_str=opts_str,
                output_table_name="tmp_chunk_origins",
                hull_expr=hull_expr,
                island_threshold=island_threshold
            )
            self.conn.execute(f"INSERT INTO {tmp_accum_table} {chunk_sql}")
            
            is_last = (idx == total_cells - 1)
            if (idx > 0 and (idx + 1) % flush_interval == 0) or is_last:
                chunk_path = temp_dir / f"flush_rout_{idx}.parquet"
                self._flush_chunk_to_disk(tmp_accum_table, chunk_path, idx, total_cells)
                
                if not is_last:
                    _recreate_routing_tmp_table()

        logger.info("       -> Registering flushed routing chunks as a virtual VIEW for zero-RAM output...")
        
        # [GLOBAL-ARC-44] Force duckdb to recognize BLOB parquet output as GEOMETRY via CAST wrapper in view
        contract = ParquetContractValidator.get_coverage_schema_contract(target_res)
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
        raise ValueError(f"[GLOBAL-ARC-25] Unknown hull method '{method}' defined for {mode}-{contour}m. Must be 'convex' or 'concave'.")