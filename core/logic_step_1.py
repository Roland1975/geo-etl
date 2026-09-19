# core/logic_step_1.py
import duckdb
import h3
import shapely.wkb
import shapely.geometry
import logging
import time
import psutil
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class Step1Processor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for all 15 Overture Maps schemas.
    """
    
    # [REG-H3-POLY-XX] Strategy mapping based on Overture Maps v1.18 taxonomy
    SCHEMA_MAPPING = {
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
    }

    def __init__(self, conn: duckdb.DuckDBPyConnection, toi_bbox: List[float], h3_resolutions: List[int], segmentize_step_m: float = 5.0):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Assign connection and bounding box parameters to class instance.
        2. Load DuckDB spatial extensions.
        3. Trigger Python UDFs registration.
        """
        # 1. Assign connection and bounding box parameters to class instance.
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m
        
        # 2. Load DuckDB spatial extensions.
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        
        # 3. Trigger Python UDFs registration.
        self._register_udfs()

    def _log_perf(self, stage: str, start_time: float, schema_context: str) -> float:
        """
        [GLOBAL-ARC-18] Granular Memory and Performance Tracking.
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Calculate elapsed time since provided start marker.
        2. Probe system for current Resident Set Size (RSS) memory utilization.
        3. Emit standard logger info containing schema context, operation stage, time, and RAM footprint.
        4. Return the current timestamp to serve as the baseline for the next operation.
        """
        # 1. Calculate elapsed time since provided start marker.
        elapsed = time.time() - start_time
        # 2. Probe system for current Resident Set Size (RSS) memory utilization.
        mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        # 3. Emit standard logger info containing schema context, operation stage, time, and RAM footprint.
        logger.info(f"   📊 [{schema_context}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
        # 4. Return the current timestamp to serve as the baseline for the next operation.
        return time.time()

    def _register_udfs(self):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Define nested Python functions for segmentization, point dumping, and H3 conversions.
        2. Register the defined scalar functions into the DuckDB connection to be called via SQL.
        """
        
        # 1. Define nested Python functions for segmentization, point dumping, and H3 conversions.
        def _segmentize_udf(geom_blob, step):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return None if blob is empty.
            2. Load WKB blob into a Shapely geometry and protect against empty intersections.
            3. Segmentize using the specified interval and dump back to WKB.
            """
            # 1. Return None if blob is empty.
            if geom_blob is None: return None
            try:
                # 2. Load WKB blob into a Shapely geometry and protect against empty intersections.
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return None
                # 3. Segmentize using the specified interval and dump back to WKB.
                return shapely.wkb.dumps(geom.segmentize(step))
            except Exception:
                return None

        def _dump_points_udf(geom_blob):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return empty list if blob is empty.
            2. Parse line strings robustly (supporting GeometryCollections) to extract Point coordinates.
            3. Return an array of WKB encoded points.
            """
            # 1. Return empty list if blob is empty.
            if geom_blob is None: return []
            try:
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return []
                
                # 2. Parse line strings robustly to extract Point coordinates.
                points = []
                geoms = geom.geoms if hasattr(geom, 'geoms') else [geom]
                
                for g in geoms:
                    if g.geom_type in ('LineString', 'LinearRing'):
                        points.extend([shapely.geometry.Point(c) for c in g.coords])
                    elif g.geom_type == 'MultiLineString':
                        for line in g.geoms:
                            points.extend([shapely.geometry.Point(c) for c in line.coords])
                
                # 3. Return an array of WKB encoded points.
                return [shapely.wkb.dumps(p) for p in points]
            except Exception:
                return []

        def _h3_latlng_to_cell_udf(lat, lng, res):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return None if coordinates are missing.
            2. Utilize the H3 library to resolve the hexadecimal cell index based on library version.
            3. Cast the hexadecimal string into a 64-bit integer.
            """
            # 1. Return None if coordinates are missing.
            if lat is None or lng is None: return None
            try:
                # 2. Utilize the H3 library to resolve the hexadecimal cell index based on library version.
                if hasattr(h3, 'latlng_to_cell'):
                    h_str = h3.latlng_to_cell(lat, lng, res)
                else:
                    h_str = h3.geo_to_h3(lat, lng, res)
                # 3. Cast the hexadecimal string into a 64-bit integer.
                return int(h_str, 16)
            except Exception:
                return None

        def _h3_polygon_wkb_to_cells_udf(geom_blob, res):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return empty list if blob is missing.
            2. Load WKB to Shapely, standardize to MultiPolygon iteration.
            3. Convert each polygon contour into a set of H3 integer cells.
            """
            # 1. Return empty list if blob is missing.
            if geom_blob is None: return []
            try:
                # 2. Load WKB to Shapely, standardize to MultiPolygon iteration.
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return []

                # [REG-H3-POLY-XX] Bypass heavy polyfill for tiny polygons delegating to ST_Centroid fallback.
                if geom.area < 1e-7:
                    return []

                cells = set()
                geoms_to_process = geom.geoms if hasattr(geom, 'geoms') else [geom]
                
                # 3. Convert each polygon contour into a set of H3 integer cells.
                for g in geoms_to_process:
                    if g.geom_type not in ('Polygon', 'MultiPolygon'):
                        continue
                    
                    geo_dict = shapely.geometry.mapping(g)
                    if hasattr(h3, 'polygon_to_cells'):
                        c = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                    else:
                        c = h3.polyfill(geo_dict, res, geo_json_conformant=True)
                    cells.update((int(x, 16) for x in c))
                return list(cells)
            except Exception:
                return []

        # 2. Register the defined scalar functions into the DuckDB connection to be called via SQL.
        # [GLOBAL-ARC-16] Force null_handling="special" to safely tolerate empty geometry intersections
        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special")
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special")
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special")
        self.conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]', null_handling="special")

    # --- ACTIVE DATA CONTRACTS & TEST VERIFICATIONS ---
    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bypass validation if target type is universally 'GEOMETRY'.
        2. Query the distinct actual geometry types present in the table.
        3. Map integer types to human-readable string names.
        4. Validate that all types conform to the strictly expected multipart contract.
        """
        # 1. Bypass validation if target type is universally 'GEOMETRY'.
        if expected_type == "GEOMETRY": return
        
        # 2. Query the distinct actual geometry types present in the table.
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        # 3. Map integer types to human-readable string names.
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        # 4. Validate that all types conform to the strictly expected multipart contract.
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def verify_schema_types(self, table_name: str, expected_types: dict) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Probe table schema using DESCRIBE.
        2. Iterate through provided types and validate presence and match.
        """
        # 1. Probe table schema using DESCRIBE.
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        
        # 2. Iterate through provided types and validate presence and match.
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Execute count query.
        2. Evaluate against expectations.
        """
        # 1. Execute count query.
        count = self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
        # 2. Evaluate against expectations.
        return count == expected_count

    def verify_densification_success(self, table_name: str, h3_col: str) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Extract the length of the H3 array for the first row.
        2. Return True if length implies multiple cells.
        """
        # 1. Extract the length of the H3 array for the first row.
        count = self.conn.execute(f"SELECT len({h3_col}) FROM {table_name} LIMIT 1").fetchone()[0]
        # 2. Return True if length implies multiple cells.
        return count > 1

    # --- CORE DYNAMIC LOGIC ---
    def _build_dynamic_misc_struct(self, source_expression: str) -> str:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Describe the incoming Parquet structure via introspection.
        2. Filter out core reserved architecture columns.
        3. Compile surviving columns into a DuckDB STRUCT creation statement.
        """
        # 1. Describe the incoming Parquet structure via introspection.
        query = f"DESCRIBE SELECT * FROM {source_expression}"
        cols = self.conn.execute(query).fetchall()
        
        # 2. Filter out core reserved architecture columns.
        reserved = {'id', 'geometry', 'theme', 'type', 'version', 'bbox', 'update_time'}
        misc_cols = [c[0] for c in cols if c[0].lower() not in reserved]
        
        # 3. Compile surviving columns into a DuckDB STRUCT creation statement.
        if not misc_cols: 
            return "{'__empty': true} AS misc"
            
        struct_def = ", ".join([f"'{col}': \"{col}\"" for col in misc_cols])
        return f"{{ {struct_def} }} AS misc"

    def _generate_h3_columns(self, strategy: str) -> str:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Iterate across all targeted H3 resolutions.
        2. Build SQL instructions tailored to 'point' or 'polygon'/'mixed' strategies.
        3. Concatenate and return the combined SQL column expressions.
        """
        cols = []
        
        # 1. Iterate across all targeted H3 resolutions.
        # [REG-H3-RES-01] Adaptative and hierarchical resolutions
        for res in self.h3_resolutions:
            # 2. Build SQL instructions tailored to 'point' or 'polygon'/'mixed' strategies.
            if strategy == "point":
                centroid = "ST_Centroid(clipped_wgs84)"
                cols.append(f"[h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})] AS h3_res{res}")
            elif strategy in ["polygon", "mixed"]:
                poly_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(clipped_wgs84), {res})"
                
                # Protect the fallback centroid against falling outside the TOI
                centroid = f"ST_Centroid(clipped_wgs84)"
                fallback = f"CASE WHEN {centroid} IS NULL THEN [] ELSE [h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})] END"
                
                cols.append(f"CASE WHEN length({poly_expr}) = 0 THEN {fallback} ELSE {poly_expr} END AS h3_res{res}")
        
        # 3. Concatenate and return the combined SQL column expressions.
        return ",\n".join(cols)

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Fetch dynamic mapping strategy based on schema entity.
        2. Map BBOX variables and prepare dynamic struct construction.
        3. Route logic to specific pipeline if processing linear networks.
        4. Alternatively, execute Polygon/Point logic via step-by-step materialized tables to enable exact performance and memory tracing.
        5. Enforce strict geometric contract on final outputs.
        """
        # 1. Fetch dynamic mapping strategy based on schema entity.
        schema_key = f"{theme}_{feature_type}"
        mapping = self.SCHEMA_MAPPING.get(schema_key, {"geom": "GEOMETRY", "strategy": "mixed"})
        
        # 2. Map BBOX variables and prepare dynamic struct construction.
        # [GLOBAL-DEF-TOI] Dynamic Bounding Box Extraction
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, {max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        misc_struct_sql = self._build_dynamic_misc_struct(source_expression)

        # Protect against mathematical degradation (e.g. Polygon intersected into LineString along the border)
        geom_filter = ""
        if "POLYGON" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')"
        elif "LINE" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')"
        elif "POINT" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')"
        
        # 3. Route logic to specific pipeline if processing linear networks.
        if mapping["strategy"] == "line":
            self._process_lines(source_expression, output_table_name, theme, feature_type, misc_struct_sql, min_lon, min_lat, max_lon, max_lat, bbox_wkt, schema_key, geom_filter)
            return

        # 4. Alternatively, execute Polygon/Point logic via step-by-step materialized tables to enable exact performance and memory tracing.
        t0 = time.time()
        
        # Stage 1: Spatial BBOX Intersection Pre-Filter
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_{schema_key} AS 
            SELECT *, '{theme}' AS theme, '{feature_type}' AS type
            FROM {source_expression}
            WHERE bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}
        """)
        t0 = self._log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        # Stage 2: Spatial Intersection
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_{schema_key}
        """)
        t0 = self._log_perf("2. Spatial Intersection", t0, schema_key)

        # Stage 3: Reprojection & Contract Filter (Only export geometry physically inside Uccle)
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_reprojected_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = self._log_perf("3. Reprojection & Contract Filter", t0, schema_key)

        # Stage 4: H3 Cell Allocation & Master Schema construction
        h3_cols_sql = self._generate_h3_columns(mapping["strategy"])
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT id, geometry, theme, type, version, misc, {h3_cols_sql}
            FROM tmp_reprojected_{schema_key}
        """)
        self._log_perf("4. H3 Indexing & Final Assembly", t0, schema_key)
        
        # 5. Enforce strict geometric contract on final outputs.
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", mapping["geom"])

    def _process_lines(self, source_expression, output_table_name, theme, feature_type, misc_struct_sql, min_lon, min_lat, max_lon, max_lat, bbox_wkt, schema_key, geom_filter):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Prepare target H3 columns across hierarchical resolutions.
        2. Materialize sequentially into granular temporary tables to enable performance profiling across BBOX filtering, intersection, densification, and H3 aggregation.
        3. Compile final destination table.
        """
        # 1. Prepare target H3 columns across hierarchical resolutions.
        h3_agg_cols, h3_select_cols = [], []
        # [REG-H3-RES-01] Adaptative and hierarchical resolutions
        for res in self.h3_resolutions:
            h3_agg_cols.append(f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}")
            h3_select_cols.append(f"h.h3_res{res}")

        # 2. Materialize sequentially into granular temporary tables to enable performance profiling.
        t0 = time.time()
        
        # Stage 1: Spatial BBOX Intersection Pre-Filter
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_lines_{schema_key} AS 
            SELECT *, '{theme}' AS theme, '{feature_type}' AS type
            FROM {source_expression}
            WHERE bbox.xmax >= {min_lon} AND bbox.xmin <= {max_lon} AND bbox.ymax >= {min_lat} AND bbox.ymin <= {max_lat}
        """)
        t0 = self._log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        # Stage 2: Spatial Intersection
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_lines_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_lines_{schema_key}
        """)
        t0 = self._log_perf("2. Spatial Intersection", t0, schema_key)

        # Stage 3: Reprojection & Structural Base
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_base_lines_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                   ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_lines_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = self._log_perf("3. Reprojection & Struct Base", t0, schema_key)

        # Stage 4: Metric Densification
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_densified_{schema_key} AS 
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(
                ST_AsWKB(geometry),
                {self.segmentize_step_m}
            )) AS geom_densified
            FROM tmp_base_lines_{schema_key}
        """)
        t0 = self._log_perf("4. Metric Densification", t0, schema_key)

        # Stage 5: Unnesting points and extracting H3
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unnested_{schema_key} AS 
            SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84
            FROM tmp_densified_{schema_key}
        """)
        t0 = self._log_perf("5. Point Unnesting (WKB -> Geometry)", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_h3_{schema_key} AS 
            SELECT id, {", ".join(h3_agg_cols)} FROM tmp_unnested_{schema_key} GROUP BY id
        """)
        t0 = self._log_perf("6. H3 Matrix Aggregation", t0, schema_key)

        # 3. Compile final destination table.
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT s.id, s.geometry, s.theme, s.type, s.version, s.misc, {", ".join(h3_select_cols)}
            FROM tmp_base_lines_{schema_key} s 
            LEFT JOIN tmp_h3_{schema_key} h ON s.id = h.id
        """)
        self._log_perf("7. Master Schema Assembly", t0, schema_key)
        
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTILINESTRING")
