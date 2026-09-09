# core/logic_step_1.py
import duckdb
import h3
import shapely.wkb
import shapely.geometry

class Step1Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection, toi_bbox: list[float], h3_resolutions: list[int], segmentize_step_m: float = 5.0):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m
        self.conn.execute("INSTALL spatial; LOAD spatial;")

        def _segmentize_udf(geom_blob, step):
            if geom_blob is None: return None
            geom = shapely.wkb.loads(geom_blob)
            return shapely.wkb.dumps(geom.segmentize(step))

        def _dump_points_udf(geom_blob):
            if geom_blob is None: return []
            geom = shapely.wkb.loads(geom_blob)
            points = []
            if geom.geom_type == 'LineString':
                points = [shapely.geometry.Point(c) for c in geom.coords]
            elif geom.geom_type == 'MultiLineString':
                for line in geom.geoms:
                    points.extend([shapely.geometry.Point(c) for c in line.coords])
            return [shapely.wkb.dumps(p) for p in points]

        def _h3_latlng_to_cell_udf(lat, lng, res):
            if lat is None or lng is None: return None
            if hasattr(h3, 'latlng_to_cell'):
                h_str = h3.latlng_to_cell(lat, lng, res)
            else:
                h_str = h3.geo_to_h3(lat, lng, res)
            return int(h_str, 16)

        def _h3_polygon_wkb_to_cells_udf(geom_blob, res):
            if geom_blob is None: return []
            geom = shapely.wkb.loads(geom_blob)
            cells = set()
            geoms_to_process = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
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

        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes)
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]')
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int)
        self.conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]')

    # --- ACTIVE DATA CONTRACT ---
    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """Raises a ValueError if the final geometry violates the strict MULTI* contract. Handles 3D WKB enums safely."""
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                # Handles 3D (Z) and Measure (M) geometries which add 1000, 2000, or 3000 to the base WKB integer
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                # Cleans up string outputs like 'MULTILINESTRING Z'
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"Geometry Contract Violation in '{table_name}': Expected strictly {expected_type.upper()}, but found {types}.")

    def verify_schema_types(self, table_name: str, expected_types: dict) -> bool:
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == expected_count

    def verify_densification_success(self, table_name: str, h3_col: str) -> bool:
        count = self.conn.execute(f"SELECT len({h3_col}) FROM {table_name} LIMIT 1").fetchone()[0]
        return count > 1

    # --- CORE LOGIC ---
    def _generate_h3_columns_points(self, wgs84_geom_col: str) -> str:
        cols = []
        for res in self.h3_resolutions:
            centroid_expr = f"ST_Centroid({wgs84_geom_col})"
            cols.append(f"[h3_latlng_to_cell_udf(ST_Y({centroid_expr}), ST_X({centroid_expr}), {res})] AS h3_res{res}")
        return ",\n                ".join(cols)

    def _generate_h3_columns_polygons(self, wgs84_geom_col: str) -> str:
        cols = []
        for res in self.h3_resolutions:
            poly_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB({wgs84_geom_col}), {res})"
            centroid_expr = f"ST_PointOnSurface({wgs84_geom_col})"
            fallback_expr = f"[h3_latlng_to_cell_udf(ST_Y({centroid_expr}), ST_X({centroid_expr}), {res})]"
            col_def = f"CASE WHEN length({poly_expr}) = 0 THEN {fallback_expr} ELSE {poly_expr} END AS h3_res{res}"
            cols.append(col_def)
        return ",\n                ".join(cols)

    def process_buildings(self, source_expression: str, output_table_name: str) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        h3_cols = self._generate_h3_columns_polygons("orig_wgs84")
        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'buildings' AS theme, 'building' AS type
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
            SELECT id, theme, type, version, orig_wgs84, geom_3812 AS geometry,
                {{ 'class': "class", 'subtype': subtype, 'height': height, 'num_floors': num_floors,
                   'level': level, 'is_underground': is_underground, 'has_parts': has_parts, 'names': names, 'sources': sources }} AS misc
            FROM reprojected
        ),
        final_schema AS (
            SELECT id, geometry, theme, type, version, misc, {h3_cols}
            FROM struct_base
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTIPOLYGON")

    def process_transportation(self, source_expression: str, output_table_name: str) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        h3_agg_cols = []
        h3_select_cols = []
        for res in self.h3_resolutions:
            h3_agg_cols.append(f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}")
            h3_select_cols.append(f"h.h3_res{res}")

        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'transportation' AS theme, 'segment' AS type
            FROM {source_expression}
            WHERE bbox.xmin >= {min_lon} AND bbox.ymin >= {min_lat} AND bbox.xmax <= {max_lon} AND bbox.ymax <= {max_lat}
        ),
        reprojected AS (
            SELECT id, theme, type, version,
                ST_Transform(ST_Multi(ST_MakeValid(geometry)), 'EPSG:4326', 'EPSG:3812') AS geom_3812,
                * EXCLUDE (id, theme, type, version, geometry)
            FROM source_filtered
        ),
        struct_base AS (
            SELECT id, theme, type, version, geom_3812 AS geometry,
                {{ 'class': "class", 'subclass': subclass, 'connectors': connectors, 'routes': routes,
                   'access_restrictions': access_restrictions, 'road_surface': road_surface, 'names': names, 'sources': sources }} AS misc
            FROM reprojected
        ),
        densified AS (
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geometry), {self.segmentize_step_m})) AS geom_densified
            FROM struct_base
        ),
        unnested_points AS (
            SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'EPSG:4326') AS pt_wgs84
            FROM densified
        ),
        h3_cells AS (
            SELECT id, {", ".join(h3_agg_cols)} FROM unnested_points GROUP BY id
        ),
        final_schema AS (
            SELECT s.id, s.geometry, s.theme, s.type, s.version, s.misc, {", ".join(h3_select_cols)}
            FROM struct_base s LEFT JOIN h3_cells h ON s.id = h.id
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTILINESTRING")

    def process_places(self, source_expression: str, output_table_name: str) -> None:
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        h3_cols = self._generate_h3_columns_points("orig_wgs84")
        sql_query = f"""
        WITH source_filtered AS (
            SELECT *, 'places' AS theme, 'place' AS type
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
            SELECT id, theme, type, version, orig_wgs84, geom_3812 AS geometry,
                {{ 'confidence': confidence, 'categories': categories, 'brand': brand, 'addresses': addresses,
                   'phones': phones, 'websites': websites, 'emails': emails, 'socials': socials, 'names': names, 'sources': sources }} AS misc
            FROM reprojected
        ),
        final_schema AS (
            SELECT id, geometry, theme, type, version, misc, {h3_cols}
            FROM struct_base
        )
        SELECT * FROM final_schema;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTIPOINT")