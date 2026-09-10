# core/logic_step_1.py
import duckdb
import h3
import shapely.wkb
import shapely.geometry
from typing import List, Dict, Any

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
            2. Load WKB blob into a Shapely geometry.
            3. Segmentize using the specified interval and dump back to WKB.
            """
            # 1. Return None if blob is empty.
            if geom_blob is None: return None
            # 2. Load WKB blob into a Shapely geometry.
            geom = shapely.wkb.loads(geom_blob)
            # 3. Segmentize using the specified interval and dump back to WKB.
            return shapely.wkb.dumps(geom.segmentize(step))

        def _dump_points_udf(geom_blob):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return empty list if blob is empty.
            2. Parse line strings and extract Point coordinates.
            3. Return an array of WKB encoded points.
            """
            # 1. Return empty list if blob is empty.
            if geom_blob is None: return []
            # 2. Parse line strings and extract Point coordinates.
            geom = shapely.wkb.loads(geom_blob)
            points = []
            if geom.geom_type == 'LineString':
                points = [shapely.geometry.Point(c) for c in geom.coords]
            elif geom.geom_type == 'MultiLineString':
                for line in geom.geoms:
                    points.extend([shapely.geometry.Point(c) for c in line.coords])
            # 3. Return an array of WKB encoded points.
            return [shapely.wkb.dumps(p) for p in points]

        def _h3_latlng_to_cell_udf(lat, lng, res):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return None if coordinates are missing.
            2. Utilize the H3 library to resolve the hexadecimal cell index based on library version.
            3. Cast the hexadecimal string into a 64-bit integer.
            """
            # 1. Return None if coordinates are missing.
            if lat is None or lng is None: return None
            # 2. Utilize the H3 library to resolve the hexadecimal cell index based on library version.
            if hasattr(h3, 'latlng_to_cell'):
                h_str = h3.latlng_to_cell(lat, lng, res)
            else:
                h_str = h3.geo_to_h3(lat, lng, res)
            # 3. Cast the hexadecimal string into a 64-bit integer.
            return int(h_str, 16)

        def _h3_polygon_wkb_to_cells_udf(geom_blob, res):
            """
            [GLOBAL-DOC-2] Algorithmic workflow:
            1. Return empty list if blob is missing.
            2. Load WKB to Shapely, standardize to MultiPolygon iteration.
            3. Convert each polygon contour into a set of H3 integer cells.
            """
            # 1. Return empty list if blob is missing.
            if geom_blob is None: return []
            # 2. Load WKB to Shapely, standardize to MultiPolygon iteration.
            geom = shapely.wkb.loads(geom_blob)
            cells = set()
            geoms_to_process = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
            
            # 3. Convert each polygon contour into a set of H3 integer cells.
            for g in geoms_to_process:
                geo_dict = shapely.geometry.mapping(g)
                try:
                    if hasattr(h3, 'polygon_to_cells'):
                        c = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                    else:
                        c = h3.polyfill(geo_dict, res, geo_json_conformant=True)
                    cells.update([int(x, 16) for x in c])
                except Exception:
                    pass
            return list(cells)

        # 2. Register the defined scalar functions into the DuckDB connection to be called via SQL.
        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes)
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]')
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int)
        self.conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]')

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
                centroid = "ST_Centroid(orig_wgs84)"
                cols.append(f"[h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})] AS h3_res{res}")
            elif strategy in ["polygon", "mixed"]:
                poly_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(orig_wgs84), {res})"
                centroid = "ST_PointOnSurface(orig_wgs84)"
                fallback = f"[h3_latlng_to_cell_udf(ST_Y({centroid}), ST_X({centroid}), {res})]"
                cols.append(f"CASE WHEN length({poly_expr}) = 0 THEN {fallback} ELSE {poly_expr} END AS h3_res{res}")
        
        # 3. Concatenate and return the combined SQL column expressions.
        return ",\n".join(cols)

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Fetch dynamic mapping strategy based on schema entity.
        2. Map BBOX variables and prepare dynamic struct construction.
        3. Route logic to specific pipeline if processing linear networks.
        4. Or compile native spatial pre-filter and H3 assignment CTEs.
        5. Execute SQL creation statement.
        6. Enforce strict geometric contract on final outputs.
        """
        # 1. Fetch dynamic mapping strategy based on schema entity.
        schema_key = f"{theme}_{feature_type}"
        mapping = self.SCHEMA_MAPPING.get(schema_key, {"geom": "GEOMETRY", "strategy": "mixed"})
        
        # 2. Map BBOX variables and prepare dynamic struct construction.
        # [GLOBAL-DEF-TOI] Dynamic Bounding Box Extraction
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        misc_struct_sql = self._build_dynamic_misc_struct(source_expression)
        
        # 3. Route logic to specific pipeline if processing linear networks.
        if mapping["strategy"] == "line":
            self._process_lines(source_expression, output_table_name, theme, feature_type, misc_struct_sql, min_lon, min_lat, max_lon, max_lat)
        else:
            # 4. Or compile native spatial pre-filter and H3 assignment CTEs.
            h3_cols_sql = self._generate_h3_columns(mapping["strategy"])
            sql_query = f"""
            -- [REG-GEN-GEO-01] Native Spatial Pre-Filtering
            WITH source_filtered AS (
                SELECT *, '{theme}' AS theme, '{feature_type}' AS type
                FROM {source_expression}
                WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat} AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
            ),
            reprojected AS (
                SELECT id, theme, type, version,
                    ST_Multi(ST_MakeValid(geometry)) AS orig_wgs84,
                    ST_Transform(ST_Multi(ST_MakeValid(geometry)), 'EPSG:4326', 'EPSG:3812') AS geom_3812,
                    * EXCLUDE (id, theme, type, version, geometry)
                FROM source_filtered
            ),
            struct_base AS (
                SELECT id, theme, type, version, orig_wgs84, geom_3812 AS geometry, {misc_struct_sql}
                FROM reprojected
            ),
            -- [REG-H3-SCH-01] Master Table Schema definition
            final_schema AS (
                SELECT id, geometry, theme, type, version, misc, {h3_cols_sql}
                FROM struct_base
            )
            SELECT * FROM final_schema;
            """
            # 5. Execute SQL creation statement.
            self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
            
        # 6. Enforce strict geometric contract on final outputs.
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", mapping["geom"])

    def _process_lines(self, source_expression, output_table_name, theme, feature_type, misc_struct_sql, min_lon, min_lat, max_lon, max_lat):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Prepare target H3 columns across hierarchical resolutions.
        2. Construct specific CTE focusing on line densification in metric scale (Lambert 2008).
        3. Compile and execute SQL statement wrapping unnested H3 assignments back into arrays.
        """
        # 1. Prepare target H3 columns across hierarchical resolutions.
        h3_agg_cols, h3_select_cols = [], []
        # [REG-H3-RES-01] Adaptative and hierarchical resolutions
        for res in self.h3_resolutions:
            h3_agg_cols.append(f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}")
            h3_select_cols.append(f"h.h3_res{res}")

        # 2. Construct specific CTE focusing on line densification in metric scale (Lambert 2008).
        sql_query = f"""
        -- [REG-GEN-GEO-01] Native Spatial Pre-Filtering
        WITH source_filtered AS (
            SELECT *, '{theme}' AS theme, '{feature_type}' AS type
            FROM {source_expression}
            WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat} AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
        ),
        struct_base AS (
            SELECT id, theme, type, version, ST_Transform(ST_Multi(ST_MakeValid(geometry)), 'EPSG:4326', 'EPSG:3812') AS geometry,
            {misc_struct_sql} FROM source_filtered
        ),
        -- [REG-H3-POLY-02] Metric densification step
        densified AS (
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geometry), {self.segmentize_step_m})) AS geom_densified
            FROM struct_base
        ),
        -- [REG-H3-POLY-XX] Line string densification to unnested points for H3 polyfill
        unnested_points AS (
            SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'EPSG:4326') AS pt_wgs84
            FROM densified
        ),
        h3_cells AS (
            SELECT id, {", ".join(h3_agg_cols)} FROM unnested_points GROUP BY id
        )
        -- [REG-H3-SCH-01] Master Table Schema definition
        SELECT s.id, s.geometry, s.theme, s.type, s.version, s.misc, {", ".join(h3_select_cols)}
        FROM struct_base s LEFT JOIN h3_cells h ON s.id = h.id;
        """
        # 3. Compile and execute SQL statement wrapping unnested H3 assignments back into arrays.
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")