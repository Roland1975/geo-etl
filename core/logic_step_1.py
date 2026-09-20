# core/logic_step_1.py
# VERSION ID: LGC12
import duckdb
import h3
import shapely.wkb
import shapely.geometry
import logging
import time
import psutil
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class Step1Processor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for all 15 Overture Maps schemas.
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
    }

    def __init__(self, conn: duckdb.DuckDBPyConnection, toi_bbox: List[float], h3_resolutions: List[int], segmentize_step_m: float = 5.0):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m
        
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        self._register_udfs()

    def _log_perf(self, stage: str, start_time: float, schema_context: str) -> float:
        elapsed = time.time() - start_time
        mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        logger.info(f"   📊 [{schema_context}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
        return time.time()

    def _register_udfs(self) -> None:
        
        def _segmentize_udf(geom_blob: Optional[bytes], step: float) -> Optional[bytes]:
            if geom_blob is None: return None
            try:
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return None
                return shapely.wkb.dumps(geom.segmentize(step))
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error in _segmentize_udf: {e}")
                raise e

        def _dump_points_udf(geom_blob: Optional[bytes]) -> List[bytes]:
            if geom_blob is None: return []
            try:
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return []
                
                points = []
                geoms = geom.geoms if hasattr(geom, 'geoms') else [geom]
                
                for g in geoms:
                    if g.geom_type in ('LineString', 'LinearRing'):
                        points.extend([shapely.geometry.Point(c) for c in g.coords])
                    elif g.geom_type == 'MultiLineString':
                        for line in g.geoms:
                            points.extend([shapely.geometry.Point(c) for c in line.coords])
                
                return [shapely.wkb.dumps(p) for p in points]
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error in _dump_points_udf: {e}")
                raise e

        def _h3_latlng_to_cell_udf(lat: Optional[float], lng: Optional[float], res: int) -> Optional[int]:
            if lat is None or lng is None: return None
            try:
                if hasattr(h3, 'latlng_to_cell'):
                    h_str = h3.latlng_to_cell(lat, lng, res)
                else:
                    h_str = h3.geo_to_h3(lat, lng, res)
                return int(h_str, 16)
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error in _h3_latlng_to_cell_udf for lat {lat}, lng {lng}: {e}")
                raise e

        def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
            if geom_blob is None: return []
            try:
                geom = shapely.wkb.loads(geom_blob)
                if geom.is_empty: return []

                if geom.area < 1e-7:
                    return []

                cells: set[int] = set()
                geoms_to_process = geom.geoms if hasattr(geom, 'geoms') else [geom]
                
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
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
                raise e

        self.conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special") # type: ignore
        self.conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special") # type: ignore
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore
        self.conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]', null_handling="special") # type: ignore

    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        if expected_type == "GEOMETRY": return
        
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def verify_schema_types(self, table_name: str, expected_types: Dict[str, str]) -> bool:
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        res = self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        return count == expected_count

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
        
        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, {max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        misc_struct_sql = self._build_dynamic_misc_struct(source_expression)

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
        t0 = self._log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_{schema_key}
        """)
        t0 = self._log_perf("2. Spatial Intersection", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_reprojected_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = self._log_perf("3. Reprojection & Contract Filter", t0, schema_key)

        h3_cols_sql = self._generate_h3_columns(mapping["strategy"])
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT id, geometry, theme, type, version, misc, to_json(misc) AS qgis_misc_str, {h3_cols_sql}
            FROM tmp_reprojected_{schema_key}
        """)
        self._log_perf("4. H3 Indexing & Final Assembly", t0, schema_key)
        
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", mapping["geom"])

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
        t0 = self._log_perf("1. BBOX Pre-Filtering", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_lines_{schema_key} AS 
            SELECT id, theme, type, version,
                ST_Multi(geometry) AS orig_wgs84,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84,
                {misc_struct_sql}
            FROM tmp_filtered_lines_{schema_key}
        """)
        t0 = self._log_perf("2. Spatial Intersection", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_base_lines_{schema_key} AS 
            SELECT id, theme, type, version, orig_wgs84, clipped_wgs84, misc,
                   ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812') AS geometry
            FROM tmp_intersected_lines_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        t0 = self._log_perf("3. Reprojection & Struct Base", t0, schema_key)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_densified_{schema_key} AS 
            SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(
                ST_AsWKB(geometry),
                {self.segmentize_step_m}
            )) AS geom_densified
            FROM tmp_base_lines_{schema_key}
        """)
        t0 = self._log_perf("4. Metric Densification", t0, schema_key)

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

        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            SELECT s.id, s.geometry, s.theme, s.type, s.version, s.misc, to_json(s.misc) AS qgis_misc_str, {", ".join(h3_select_cols)}
            FROM tmp_base_lines_{schema_key} s 
            LEFT JOIN tmp_h3_{schema_key} h ON s.id = h.id
        """)
        self._log_perf("7. Master Schema Assembly", t0, schema_key)
        
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTILINESTRING")