# core/logic_step_1.py
# VERSION ID: 03
import duckdb
import logging
import time
from typing import List, Dict, Any, Optional

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf
from core.utils_assertions import enforce_strict_multipart_geometry

logger = logging.getLogger(__name__)

class Step1Processor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for all schemas (Overture + GTFS).
    """
    
    SCHEMA_MAPPING: Dict[str, Dict[str, str]] = {
        "addresses_address": {"geom": "MULTIPOINT", "strategy": "point"},
        "base_bathymetry": {"geom": "GEOMETRY", "strategy": "mixed"},
        "base_infrastructure": {"geom": "GEOMETRY", "strategy": "mixed"},
        "base_land": {"geom": "GEOMETRY", "strategy": "mixed"}, 
        "base_land_cover": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "base_land_use": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "base_water": {"geom": "GEOMETRY", "strategy": "mixed"},
        "buildings_building": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "buildings_building_part": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "divisions_division": {"geom": "MULTIPOINT", "strategy": "point"},
        "divisions_division_area": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "divisions_division_boundary": {"geom": "MULTILINESTRING", "strategy": "line"},
        "places_place": {"geom": "MULTIPOINT", "strategy": "point"},
        "transportation_connector": {"geom": "MULTIPOINT", "strategy": "point"},
        "transportation_segment": {"geom": "MULTILINESTRING", "strategy": "line"},
        "transit_stop": {"geom": "MULTIPOINT", "strategy": "point"},      
        "transit_route": {"geom": "MULTILINESTRING", "strategy": "line"},   
    }

    def __init__(self, conn: duckdb.DuckDBPyConnection, toi_bbox: List[float], h3_resolutions: List[int], segmentize_step_m: float = 5.0):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m
        
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        register_core_spatial_udfs(self.conn)

    def verify_schema_types(self, table_name: str, expected_types: Dict[str, str]) -> bool:
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_densification_success(self, table_name: str, h3_col: str) -> bool:
        res = self.conn.execute(f"SELECT len({h3_col}) FROM {table_name} LIMIT 1").fetchone()
        count = res[0] if res else 0
        return count > 1

    def _build_dynamic_misc_struct(self, source_expression: str) -> str:
        query = f"DESCRIBE SELECT * FROM {source_expression}"
        cols = self.conn.execute(query).fetchall()
        
        reserved = {'id', 'geometry', 'theme', 'type', 'version', 'bbox', 'update_time'}
        misc_cols = [c[0] for c in cols if c[0].lower() not in reserved]
        
        if not misc_cols: 
            return "{'__empty': true} AS misc"
            
        struct_def = ", ".join([f"'{col}': \"{col}\"" for col in misc_cols])
        return f"{{ {struct_def} }} AS misc"

    def _generate_h3_columns(self, strategy: str) -> str:
        cols = []
        for res in self.h3_resolutions:
            if strategy == "point":
                centroid = "ST_Centroid(clipped_wgs84)"
                h3_val = f"[h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})]"
            elif strategy in ["polygon", "mixed"]:
                poly_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(clipped_wgs84), {res})"
                centroid = f"ST_Centroid(clipped_wgs84)"
                fallback = f"CASE WHEN {centroid} IS NULL THEN [] ELSE [h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})] END"
                h3_val = f"CASE WHEN length({poly_expr}) = 0 THEN {fallback} ELSE {poly_expr} END"
            
            cols.append(f"{h3_val} AS h3_res{res}")
            # [UI-QGIS-06] QGIS Bypass: Native Array-to-String Casting for OGR compatibility
            cols.append(f"CAST({h3_val} AS VARCHAR) AS h3_res{res}_str")
        return ",\n".join(cols)

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str) -> None:
        schema_key = f"{theme}_{feature_type}"
        mapping = self.SCHEMA_MAPPING.get(schema_key, {"geom": "GEOMETRY", "strategy": "mixed"})
        
        misc_struct_sql = self._build_dynamic_misc_struct(source_expression)
        
        # [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit
        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Step 1. Short-circuiting execution.")
            h3_cols_empty = []
            for res_val in self.h3_resolutions:
                h3_cols_empty.append(f"[]::BIGINT[] AS h3_res{res_val}")
                h3_cols_empty.append(f"NULL::VARCHAR AS h3_res{res_val}_str")
            
            h3_sql = ", ".join(h3_cols_empty)
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    id::VARCHAR AS id,
                    NULL::GEOMETRY AS geometry,
                    theme::VARCHAR AS theme,
                    type::VARCHAR AS type,
                    version::INTEGER AS version,
                    {misc_struct_sql},
                    NULL::VARCHAR AS qgis_misc_str,
                    {h3_sql}
                FROM {source_expression}
                WHERE 1=0
            """)
            return

        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, {max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"

        geom_filter = ""
        if "POLYGON" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')"
        elif "LINE" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')"
        elif "POINT" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')"
        
        if mapping["strategy"] == "line":
            self._process_lines(source_expression, output_table_name, theme, feature_type, misc_struct_sql, min_lon, min_lat, max_lon, max_lat, bbox_wkt, schema_key, geom_filter)
            return

        t0 = time.time()
        
        # [REG-GEN-GEO-01] Pre-Filtering out of bounds geometries strictly
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_{schema_key} AS 
            SELECT *, '{theme}' AS theme, '{feature_type}' AS type
            FROM {source_expression}
            WHERE bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}
        """)
        t0 = log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_{schema_key}
        """)
        t0 = log_perf("2. Spatial Intersection", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_reprojected_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = log_perf("3. Reprojection & Contract Filter", t0, schema_key)

        h3_cols_sql = self._generate_h3_columns(mapping["strategy"])
        
        # [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion) : CAST(to_json) et geometry::GEOMETRY
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT id, geometry::GEOMETRY AS geometry, theme, type, version, misc, CAST(to_json(misc) AS VARCHAR) AS qgis_misc_str, {h3_cols_sql}
            FROM tmp_reprojected_{schema_key}
        """)
        log_perf("4. H3 Indexing & Final Assembly", t0, schema_key)
        
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])

    def _process_lines(self, source_expression: str, output_table_name: str, theme: str, feature_type: str, misc_struct_sql: str, min_lon: float, min_lat: float, max_lon: float, max_lat: float, bbox_wkt: str, schema_key: str, geom_filter: str) -> None:
        h3_agg_cols, h3_select_cols = [], []
        for res in self.h3_resolutions:
            h3_agg_cols.append(f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}")
            h3_agg_cols.append(f"CAST(list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS VARCHAR) AS h3_res{res}_str")
            h3_select_cols.append(f"h.h3_res{res}")
            h3_select_cols.append(f"h.h3_res{res}_str")

        t0 = time.time()
        
        # [REG-GEN-GEO-01] Pre-Filtering out of bounds geometries strictly
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_lines_{schema_key} AS 
            SELECT *, '{theme}' AS theme, '{feature_type}' AS type
            FROM {source_expression}
            WHERE bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}
        """)
        t0 = log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_lines_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_lines_{schema_key}
        """)
        t0 = log_perf("2. Spatial Intersection", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_base_lines_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                   ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_lines_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = log_perf("3. Reprojection & Struct Base", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_densified_{schema_key} AS 
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(
                ST_AsWKB(geometry),
                {self.segmentize_step_m}
            )) AS geom_densified
            FROM tmp_base_lines_{schema_key}
        """)
        t0 = log_perf("4. Metric Densification", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unnested_{schema_key} AS 
            SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84
            FROM tmp_densified_{schema_key}
        """)
        t0 = log_perf("5. Point Unnesting (WKB -> Geometry)", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_h3_{schema_key} AS 
            SELECT id, {", ".join(h3_agg_cols)} FROM tmp_unnested_{schema_key} GROUP BY id
        """)
        t0 = log_perf("6. H3 Matrix Aggregation", t0, schema_key)

        # [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion)
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT s.id, s.geometry::GEOMETRY AS geometry, s.theme, s.type, s.version, s.misc, CAST(to_json(s.misc) AS VARCHAR) AS qgis_misc_str, {", ".join(h3_select_cols)}
            FROM tmp_base_lines_{schema_key} s 
            LEFT JOIN tmp_h3_{schema_key} h ON s.id = h.id
        """)
        log_perf("7. Master Schema Assembly", t0, schema_key)
        
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", "MULTILINESTRING")