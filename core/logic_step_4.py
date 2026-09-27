# core/logic_step_4.py
# VERSION ID: LGC40
import duckdb
import requests
import json
import logging
import psutil
import threading
import pyarrow as pa
import concurrent.futures
import h3
from typing import List, Dict, Any, Optional

from core.udfs_spatial import _segmentize_udf, _dump_points_udf, _h3_latlng_to_cell_udf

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

        # [REG-H3-OVL-01] Broad/Narrow Phase Coverage Matrix Evaluator
        def _h3_coverage_matrix_udf(geom_blob_wgs84: Optional[bytes], res: int) -> dict:
            if geom_blob_wgs84 is None: return {'cells': [], 'overlap': []}
            try:
                import shapely.wkb
                import shapely.geometry
                import h3
                
                geom = shapely.wkb.loads(geom_blob_wgs84)
                if geom.is_empty: return {'cells': [], 'overlap': []}
                
                polygons = geom.geoms if hasattr(geom, 'geoms') else [geom]
                all_cells = []
                all_overlaps = []
                
                def get_cell_geom(h: str) -> shapely.geometry.Polygon:
                    if hasattr(h3, 'cell_to_boundary'): boundary = h3.cell_to_boundary(h)
                    else: boundary = h3.h3_to_geo_boundary(h)
                    coords = [(pt[1], pt[0]) for pt in boundary] # Convert (lat, lng) to (lng, lat)
                    if coords[0] != coords[-1]: coords.append(coords[0])
                    return shapely.geometry.Polygon(coords)

                for poly in polygons:
                    if poly.is_empty: continue
                    
                    # Broad Phase: Core Polyfill
                    geo_dict = shapely.geometry.mapping(poly)
                    if hasattr(h3, 'polygon_to_cells'):
                        core_cells = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                    else:
                        core_cells = h3.polyfill(geo_dict, res, geo_json_conformant=True)
                        
                    core_cells_set = set(core_cells)
                    fringe_cells_set = set()
                    
                    # Empty Polyfill fallback for extremely thin polygons
                    if not core_cells_set:
                        centroid = poly.centroid
                        if hasattr(h3, 'latlng_to_cell'):
                            c_str = h3.latlng_to_cell(centroid.y, centroid.x, res)
                        else:
                            c_str = h3.geo_to_h3(centroid.y, centroid.x, res)
                        if hasattr(h3, 'grid_disk'): ring = h3.grid_disk(c_str, 1)
                        else: ring = h3.k_ring(c_str, 1)
                        fringe_cells_set.update(ring)
                    else:
                        # Narrow Phase: K-Ring 1 Border computation
                        for c in core_cells_set:
                            if hasattr(h3, 'grid_disk'): ring = h3.grid_disk(c, 1)
                            else: ring = h3.k_ring(c, 1)
                            fringe_cells_set.update(ring)
                            
                    fringe_cells_set = fringe_cells_set - core_cells_set
                    
                    # Core Cells evaluation (Overlap 0 vs 1)
                    for c in core_cells_set:
                        cg = get_cell_geom(c)
                        cg_area = cg.area
                        if cg_area > 0 and (poly.intersection(cg).area / cg_area) >= 0.99:
                            all_cells.append(int(c, 16))
                            all_overlaps.append(0)
                        else:
                            all_cells.append(int(c, 16))
                            all_overlaps.append(1)
                            
                    # Border/Fringe Cells evaluation (Strict Intersection)
                    for c in fringe_cells_set:
                        cg = get_cell_geom(c)
                        if poly.intersects(cg):
                            all_cells.append(int(c, 16))
                            all_overlaps.append(1)
                
                return {'cells': all_cells, 'overlap': all_overlaps}
            except Exception as e:
                logger.error(f"[REG-H3-OVL-01] Error in coverage matrix UDF: {e}")
                raise e

        # Explicit struct casting for DuckDB nested dictionary output
        self.conn.create_function(
            "h3_coverage_matrix_udf", 
            _h3_coverage_matrix_udf, 
            [bytes, int], 
            'STRUCT(cells BIGINT[], overlap TINYINT[])', 
            null_handling="special"
        ) # type: ignore

        # Valhalla Vectorized PyArrow UDF [GLOBAL-ARC-20]
        def _valhalla_isochrone_arrow_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array) -> pa.Array:
            lons = lon_col.to_pylist()
            lats = lat_col.to_pylist()
            costings = costing_col.to_pylist()
            contours = contour_col.to_pylist()
            batch_size = len(lons)
            
            if batch_size == 0:
                return pa.array([], type=pa.string())
            
            costing_val = costings[0] if costings else "unknown"
            contour_val = contours[0] if contours else 0
            self._update_progress(costing_val, contour_val, batch_size)
            
            with requests.Session() as session:
                def fetch(idx: int) -> Optional[str]:
                    lon, lat, costing, contour = lons[idx], lats[idx], costings[idx], contours[idx]
                    if lon is None or lat is None: return None
                    
                    mode_profile = self.smoothing_profiles.get(str(costing), {})
                    contour_profile = mode_profile.get(contour, {})
                    denoise_val = contour_profile.get("denoise", 0.1)
                    generalize_val = contour_profile.get("generalize", 10.0)
                    
                    payload = {
                        "locations": [{"lat": lat, "lon": lon}],
                        "costing": costing,
                        "contours": [{"time": contour}],
                        "polygons": True,
                        "denoise": denoise_val,
                        "generalize": generalize_val
                    }
                    try:
                        response = session.post(f"{self.api_url}/isochrone", json=payload, timeout=30)
                        response.raise_for_status()
                        data = response.json()
                        
                        if "features" in data and len(data["features"]) > 0:
                            geom = data["features"][0].get("geometry")
                            if geom and "coordinates" in geom:
                                return str(json.dumps(geom))
                        
                        raise ValueError(f"[REG-VAL-02] Invalid API format for [{lat}, {lon}]. Missing coordinates.")
                        
                    except Exception as e:
                        logger.error(f"[REG-VAL-02] Valhalla API Failure for Origin [{lat}, {lon}]: {e}")
                        raise e
                        
                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                    results = list(executor.map(fetch, range(batch_size)))
                    
            return pa.array(results, type=pa.string())

        self.conn.create_function(
            "valhalla_isochrone_geojson_udf", 
            _valhalla_isochrone_arrow_udf, 
            [float, float, str, int], 
            str,
            type="arrow",
            side_effects=True,
            null_handling="special"
        ) # type: ignore

    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        if expected_type.upper() == "GEOMETRY": return
        
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        for row in rows:
            val = row[0]
            if isinstance(val, int): types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None: types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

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