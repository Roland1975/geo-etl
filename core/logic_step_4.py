# core/logic_step_4.py
# VERSION ID: LGC42
import duckdb
import logging
import psutil
import threading
import h3
from typing import List, Dict, Any, Optional

from core.udfs_spatial import _segmentize_udf, _dump_points_udf, _h3_latlng_to_cell_udf
from core.udfs_matrix import h3_coverage_matrix_udf, build_valhalla_isochrone_udf
from core.utils_assertions import enforce_strict_multipart_geometry

logger = logging.getLogger(__name__)

class Step4ValhallaProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Network-Centric Isochrones.
    Calculates dynamic origins using adaptative H3 resolution, and outputs a 
    Coverage Matrix [REG-H3-OVL-01] utilizing Broad/Narrow phase evaluation.
    Extracts the exact WGS84 native coordinate `origin_centroid` [REG-VAL-05].
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, api_url: str = "http://localhost:8002", smoothing_profiles: Optional[Dict[str, Any]] = None):
        self.conn = conn
        self.api_url = api_url
        self.smoothing_profiles = smoothing_profiles or {}
        
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        
        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        
        self._register_udfs()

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
                    logger.info(f"   ⏳ [{costing.upper()} - {contour}m] Routing Progress: {self.processed_calls}/{self.total_calls} ({pct:.0f}%) | RAM: {current_mem:.1f} MB")

    def _register_udfs(self) -> None:
        # Register core spatial densification UDFs
        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special") # type: ignore
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special") # type: ignore
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore

        def _h3_center_lng_udf(h3_index: int) -> float:
            h_str = hex(h3_index)[2:]
            return h3.cell_to_latlng(h_str)[1] if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h_str)[1]
            
        def _h3_center_lat_udf(h3_index: int) -> float:
            h_str = hex(h3_index)[2:]
            return h3.cell_to_latlng(h_str)[0] if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h_str)[0]
            
        self.conn.create_function("h3_center_lng_udf", _h3_center_lng_udf, [int], float, null_handling="special") # type: ignore
        self.conn.create_function("h3_center_lat_udf", _h3_center_lat_udf, [int], float, null_handling="special") # type: ignore

        # [REG-H3-OVL-01] Explicit struct casting for DuckDB nested dictionary output
        self.conn.create_function(
            "h3_coverage_matrix_udf", 
            h3_coverage_matrix_udf, 
            [bytes, int], 
            'STRUCT(cells BIGINT[], overlap TINYINT[])', 
            null_handling="special"
        ) # type: ignore

        # Valhalla Vectorized PyArrow UDF [GLOBAL-ARC-20] via Factory
        valhalla_arrow_udf = build_valhalla_isochrone_udf(self.api_url, self.smoothing_profiles, self._update_progress)
        self.conn.create_function(
            "valhalla_isochrone_geojson_udf", 
            valhalla_arrow_udf, 
            [float, float, str, int], 
            str,
            type="arrow",
            side_effects=True,
            null_handling="special"
        ) # type: ignore

    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """[GLOBAL-ARC-31] Delegated to core.utils_assertions to optimize tokens."""
        enforce_strict_multipart_geometry(self.conn, table_name, geom_col, expected_type)

    def process_isochrones(self, source_expression: str, output_table_name: str, costing: str, contour: int, target_res: int, h3_resolutions: Optional[List[int]] = None) -> None:
        """
        [REG-H3-SCH-03] Generates Network-Centric Isochrones and Coverage Matrices.
        Uses origin_centroid [REG-VAL-05] strictly extracted from physical network traces.
        """
        # [GLOBAL-ARC-25] Defaults injected dynamically to prevent unit tests breakage
        if h3_resolutions is None:
            h3_resolutions = [8, 9, 10]
            
        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT geometry FROM {source_expression}").fetchone()
            col_type = str(desc_info[1]).upper() if desc_info else "GEOMETRY"
        except duckdb.BinderException:
            logger.warning(f"Table missing in {source_expression}. Skipping Routing execution.")
            
            # Dynamic Empty Fallback including origin_centroid
            empty_cols = ["NULL::BIGINT AS origin_h3", "NULL::GEOMETRY AS origin_centroid", "NULL AS costing", "NULL::INTEGER AS contour"]
            for res in h3_resolutions:
                empty_cols.append(f"{{'cells': []::BIGINT[], 'overlap': []::TINYINT[]}} AS coverage_res{res}")
            empty_cols.append("NULL::GEOMETRY AS isochrone_geom")
            empty_sql = ", ".join(empty_cols)
            
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT {empty_sql} WHERE 1=0")
            return
            
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"
        
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_valhalla_inputs_{output_table_name} AS
            WITH segments AS (
                SELECT {geom_expr} AS geom FROM {source_expression} 
                WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')
            ),
            densified AS (
                SELECT ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geom), 5.0)) AS geom FROM segments
            ),
            points AS (
                SELECT ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84 
                FROM densified
            ),
            origins AS (
                SELECT 
                    h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {target_res}) AS origin_h3,
                    FIRST(pt_wgs84) AS origin_centroid
                FROM points WHERE pt_wgs84 IS NOT NULL
                GROUP BY 1
            )
            SELECT origin_h3, origin_centroid, ST_X(origin_centroid) AS lon, ST_Y(origin_centroid) AS lat
            FROM origins WHERE origin_h3 IS NOT NULL
        """)

        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM tmp_valhalla_inputs_{output_table_name}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        # Dynamic SELECT Columns construction based on config resolutions
        select_cols = ["origin_h3", "origin_centroid", "costing", "contour"]
        for res in h3_resolutions:
            select_cols.append(f"h3_coverage_matrix_udf(ST_AsWKB(ST_Transform(isochrone_geom, 'EPSG:3812', 'OGC:CRS84')), {res}) AS coverage_res{res}")
        select_cols.append("isochrone_geom")
        select_sql = ",\n            ".join(select_cols)

        sql_query = f"""
        WITH valhalla_api AS (
            SELECT origin_h3, origin_centroid, valhalla_isochrone_geojson_udf(lon, lat, '{costing}', {contour}) AS geojson_str
            FROM tmp_valhalla_inputs_{output_table_name}
        ),
        geoms AS (
            SELECT 
                origin_h3, origin_centroid, '{costing}' AS costing, {contour} AS contour,
                ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson_str), 'OGC:CRS84', 'EPSG:3812'))) AS isochrone_geom
            FROM valhalla_api WHERE geojson_str IS NOT NULL
        )
        SELECT 
            {select_sql}
        FROM geoms;
        """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.conn.execute(f"DROP TABLE tmp_valhalla_inputs_{output_table_name}")
        
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()
        if res_cnt and res_cnt[0] > 0:
            self.enforce_strict_multipart_geometry(output_table_name, "isochrone_geom", "MULTIPOLYGON")