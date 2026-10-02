# core/logic_step_4.py
# VERSION ID: 08
import json
import duckdb
import logging
import psutil
import threading
import h3
from typing import List, Dict, Any, Optional

from core.udfs_spatial import (
    _segmentize_udf, 
    _dump_points_udf, 
    _h3_latlng_to_cell_udf,
    _h3_cells_to_multipolygon_wkb_udf,
    adaptive_hull_wkb,
    parse_hull_profile
)
from core.udfs_matrix import h3_polyfill_udf, build_valhalla_isochrone_udf
from core.utils_assertions import enforce_strict_multipart_geometry
from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

class Step4ValhallaProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Network-Centric Isochrones.
    Calculates dynamic origins using Asymmetric Seeding [REG-VAL-04] and outputs a Flattened
    Macro/Micro Table [REG-H3-OVL-01] optimized for Broad/Narrow phase SQL intersections.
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
        self.habitable_roads_classes = habitable_roads_classes or ['primary', 'secondary', 'tertiary', 'residential']
        self.segmentize_step_m = segmentize_step_m
        self.valhalla_timeout_sec = valhalla_timeout_sec
        
        # [GLOBAL-ARC-25] Rattachement direct à la configuration injectée ou au SSOT
        if config is not None:
            self.config = config
        else:
            from config.settings import CONFIG
            self.config = CONFIG
        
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
        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special") # type: ignore
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special") # type: ignore
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore
        self.conn.create_function("h3_cells_to_multipolygon_wkb_udf", _h3_cells_to_multipolygon_wkb_udf, ['BIGINT[]'], bytes, null_handling="special") # type: ignore

        # [REG-VAL-06] UDF Morphologique Adaptative
        self.conn.create_function("adaptive_hull_wkb", adaptive_hull_wkb, [bytes, str, float, float], bytes, null_handling="special") # type: ignore

        # [REG-H3-OVL-01] Flat Native Polyfill Strategy
        self.conn.create_function(
            "h3_polyfill_udf", 
            h3_polyfill_udf, 
            [bytes, int], 
            'BIGINT[]', 
            null_handling="special"
        ) # type: ignore

        def _h3_to_parent_udf(h3_index: int, parent_res: int) -> int:
            if h3_index is None: return 0
            try:
                h_str = hex(h3_index)[2:]
                p_str = h3.cell_to_parent(h_str, parent_res) if hasattr(h3, 'cell_to_parent') else h3.h3_to_parent(h_str, parent_res)
                return int(p_str, 16)
            except Exception:
                return 0
                
        self.conn.create_function("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special") # type: ignore

        # [REG-VAL-05] Mathematical Centroid Extraction for Fast Tabular Mode
        def _h3_cell_to_lat_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[0] if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h_str)[0]
            except Exception: return 0.0

        def _h3_cell_to_lng_udf(h3_index: int) -> float:
            if h3_index is None: return 0.0
            try:
                h_str = hex(h3_index)[2:]
                return h3.cell_to_latlng(h_str)[1] if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h_str)[1]
            except Exception: return 0.0

        self.conn.create_function("h3_cell_to_lat_udf", _h3_cell_to_lat_udf, [int], float, null_handling="special") # type: ignore
        self.conn.create_function("h3_cell_to_lng_udf", _h3_cell_to_lng_udf, [int], float, null_handling="special") # type: ignore

        # Valhalla Vectorized PyArrow UDF [GLOBAL-ARC-20] via Factory
        valhalla_arrow_udf = build_valhalla_isochrone_udf(self.api_url, self.smoothing_profiles, self._update_progress, self.valhalla_timeout_sec)
        self.conn.create_function(
            "valhalla_isochrone_geojson_udf", 
            valhalla_arrow_udf, 
            [float, float, str, int, str], 
            str,
            type="arrow",
            side_effects=True,
            null_handling="special"
        ) # type: ignore

    def process_isochrones(self, source_expression: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        """
        [REG-H3-SCH-03] Generates Network-Centric Isochrones and Flattened Macro/Micro Tables.
        [REG-VAL-04] Implements Asymmetric Seeding to strictly optimize centroid extractions.
        [REG-VAL-06] Applies parametric hull geometry resolution (Convex vs Concave Smoothed).
        [GLOBAL-ARC-32] Strict Geometric Lineage & [GLOBAL-ARC-33] Anti-Unnest Rule implementation.
        """
        costing = str(profile.get("mode", "auto"))
        contour = int(profile.get("contour", 5))
        target_res = int(profile.get("target_res", 9))
        origin_res = int(profile.get("origin_res", 8))
        
        opts = {k: v for k, v in profile.items() if k not in ["mode", "contour", "target_res", "origin_res"]}
        opts_str = json.dumps(opts) if opts else ""
            
        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            columns = {str(row[0]): str(row[1]).upper() for row in desc_info}
            col_type = columns.get("geometry", "GEOMETRY")
        except duckdb.BinderException:
            logger.warning(f"Table missing in {source_expression}. Skipping Routing execution.")
            contract = ParquetContractValidator.get_coverage_schema_contract(target_res)
            empty_cols = []
            for col_name, col_type_expected in contract.items():
                if col_type_expected == 'GEOMETRY':
                    empty_cols.append(f"NULL::GEOMETRY AS {col_name}")
                elif col_type_expected.endswith('[]'):
                    empty_cols.append(f"[]::{col_type_expected} AS {col_name}")
                elif col_type_expected == 'INTEGER':
                    empty_cols.append(f"NULL::INTEGER AS {col_name}")
                else:
                    empty_cols.append(f"NULL::{col_type_expected} AS {col_name}")
            
            empty_sql = ", ".join(empty_cols)
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT {empty_sql} WHERE 1=0")
            return
            
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"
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

        if has_origin_res:
            logger.info(f"   [REG-VAL-04] Origin Res {origin_res} detected. Using Fast Tabular Mode (Mathematical Centroids).")
            origins_sql = f"""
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
            """
        else:
            logger.info(f"   [REG-VAL-04] Origin Res {origin_res} missing. Using Dynamic Geometric Mode (Densification).")
            origins_sql = f"""
                WITH segments AS (
                    SELECT {geom_expr} AS geom 
                    FROM {source_expression} 
                    WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')
                      AND {class_filter}
                ),
                densified AS (
                    SELECT ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geom), {self.segmentize_step_m})) AS geom FROM segments
                ),
                points AS (
                    SELECT ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84 
                    FROM densified
                ),
                origins AS (
                    SELECT 
                        h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {origin_res}) AS origin_h3,
                        FIRST(pt_wgs84) AS origin_centroid
                    FROM points WHERE pt_wgs84 IS NOT NULL
                    GROUP BY 1
                )
                SELECT origin_h3, ST_X(origin_centroid) AS lon, ST_Y(origin_centroid) AS lat
                FROM origins 
                WHERE origin_h3 IS NOT NULL
                ORDER BY origin_h3 ASC
            """

        self.conn.execute(f"CREATE TEMP TABLE tmp_valhalla_inputs_{output_table_name} AS {origins_sql}")

        res_poi = self.conn.execute(f"SELECT COUNT(*) FROM tmp_valhalla_inputs_{output_table_name}").fetchone()
        self.total_calls = res_poi[0] if res_poi else 0
        self.processed_calls = 0

        # [REG-VAL-06] Expression SQL dynamique de l'enveloppe calculée sur geom_cells_3812
        hull_expr = get_hull_sql_expression(self.config, costing, contour, geom_cells_col="geom_cells_3812")

        # [GLOBAL-ARC-32] & [GLOBAL-ARC-33] Calculation strictly before UNNEST with accurate topological lineage
        if target_res == 9:
            sql_query = f"""
            WITH valhalla_api AS (
                SELECT origin_h3, valhalla_isochrone_geojson_udf(lon, lat, '{costing}', {contour}, '{opts_str}') AS geojson_str
                FROM tmp_valhalla_inputs_{output_table_name}
            ),
            geoms AS (
                SELECT 
                    origin_h3, '{costing}' AS costing, {contour} AS contour,
                    ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson_str), 'OGC:CRS84', 'EPSG:3812'))) AS geom_valhalla
                FROM valhalla_api WHERE geojson_str IS NOT NULL
            ),
            cells AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla,
                    h3_polyfill_udf(ST_AsWKB(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')), 9) AS h3_cells_array
                FROM geoms
            ),
            hulls AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla, h3_cells_array,
                    ST_Transform(ST_GeomFromWKB(h3_cells_to_multipolygon_wkb_udf(h3_cells_array)), 'OGC:CRS84', 'EPSG:3812') AS geom_cells_3812
                FROM cells
            ),
            final_hulls AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla, h3_cells_array,
                    ST_Multi({hull_expr}) AS geom_h3_hull
                FROM hulls
            )
            SELECT 
                origin_h3, costing, contour,
                unnest(h3_cells_array) AS h3_cell_res9,
                geom_valhalla,
                geom_h3_hull
            FROM final_hulls;
            """
        else:
            sql_query = f"""
            WITH valhalla_api AS (
                SELECT origin_h3, valhalla_isochrone_geojson_udf(lon, lat, '{costing}', {contour}, '{opts_str}') AS geojson_str
                FROM tmp_valhalla_inputs_{output_table_name}
            ),
            geoms AS (
                SELECT 
                    origin_h3, '{costing}' AS costing, {contour} AS contour,
                    ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson_str), 'OGC:CRS84', 'EPSG:3812'))) AS geom_valhalla
                FROM valhalla_api WHERE geojson_str IS NOT NULL
            ),
            cells AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla,
                    h3_polyfill_udf(ST_AsWKB(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')), 10) AS h3_cells_array
                FROM geoms
            ),
            hulls AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla, h3_cells_array,
                    ST_Transform(ST_GeomFromWKB(h3_cells_to_multipolygon_wkb_udf(h3_cells_array)), 'OGC:CRS84', 'EPSG:3812') AS geom_cells_3812
                FROM cells
            ),
            final_hulls AS (
                SELECT 
                    origin_h3, costing, contour, geom_valhalla, h3_cells_array,
                    ST_Multi({hull_expr}) AS geom_h3_hull
                FROM hulls
            ),
            unnested AS (
                SELECT 
                    origin_h3, costing, contour,
                    unnest(h3_cells_array) AS h3_cell_res10,
                    geom_valhalla,
                    geom_h3_hull
                FROM final_hulls
            )
            SELECT 
                origin_h3, costing, contour,
                h3_cell_res10,
                h3_to_parent_udf(h3_cell_res10, 9) AS parent_h3_res9,
                geom_valhalla,
                geom_h3_hull
            FROM unnested;
            """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.conn.execute(f"DROP TABLE tmp_valhalla_inputs_{output_table_name}")
        
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()
        if res_cnt and res_cnt[0] > 0:
            enforce_strict_multipart_geometry(self.conn, output_table_name, "geom_valhalla", "MULTIPOLYGON")
            enforce_strict_multipart_geometry(self.conn, output_table_name, "geom_h3_hull", "MULTIPOLYGON")


def get_hull_sql_expression(
    config: Dict[str, Any], 
    mode: str, 
    contour: int, 
    geom_cells_col: str = "geom_cells_3812"
) -> str:
    """
    [REG-VAL-06] Generates the optimal DuckDB SQL clause for geom_h3_hull based on the INI configuration.
    Uses native C++ ST_ConvexHull when convex is requested, or the Shapely adaptive UDF for concave/smoothed hulls.
    [GLOBAL-ARC-25] Strictly reads required parameters without permissive defaults.
    """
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