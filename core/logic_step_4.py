# core/logic_step_4.py
# VERSION ID: LGC35
import duckdb
import requests
import json
import logging
import psutil
import threading
import pyarrow as pa
import concurrent.futures
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class Step4ValhallaProcessor:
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

    def _update_progress(self, costing: str, batch_size: int = 1) -> None:
        # [GLOBAL-ARC-19] Thread-safe progress tracking
        with self.lock:
            self.processed_calls += batch_size
            current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
            
            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem
            
            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                if self.processed_calls % interval == 0 or self.processed_calls >= self.total_calls:
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    logger.info(f"   ⏳ [{costing.upper()}] Routing Progress: {self.processed_calls}/{self.total_calls} ({pct:.0f}%) | RAM: {current_mem:.1f} MB")

    def _register_udfs(self) -> None:
        def _valhalla_isochrone_arrow_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array) -> pa.Array:
            # [GLOBAL-ARC-20] Arrow vectorized batches
            lons = lon_col.to_pylist()
            lats = lat_col.to_pylist()
            costings = costing_col.to_pylist()
            contours = contour_col.to_pylist()
            batch_size = len(lons)
            
            if batch_size == 0:
                return pa.array([], type=pa.string())
            
            costing_val = costings[0] if costings else "unknown"
            self._update_progress(costing_val, batch_size)
            
            # [GLOBAL-ARC-21] TCP Connection Pooling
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
                        
                        raise ValueError(f"[REG-VAL-02] Invalid Valhalla API response format for [{lat}, {lon}]. Missing valid geometry coordinates.")
                        
                    except Exception as e:
                        # [GLOBAL-ARC-27] Strict Exception Bubbling (Fail-Fast for Network Errors)
                        logger.error(f"[REG-VAL-02] Valhalla API Failure for Origin [{lat}, {lon}]: {e}")
                        raise e
                        
                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                    results = list(executor.map(fetch, range(batch_size)))
                    
            return pa.array(results, type=pa.string())

        # [GLOBAL-ARC-16] side_effects=True prevents double optimizer execution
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
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def process_isochrones(self, source_expression: str, output_table_name: str, costing: str, contours: List[int], macro_res: int = 8) -> None:
        """
        [REG-H3-SCH-03] Resolves Isochrones while embedding the spatial macro-anchor mapping for UI processing.
        """
        try:
            res_poi = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
            poi_count = res_poi[0] if res_poi else 0
            self.total_calls = poi_count * len(contours)
            self.processed_calls = 0
        except Exception:
            self.total_calls = 0

        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT geometry FROM {source_expression}").fetchone()
            col_type = str(desc_info[1]).upper() if desc_info else "GEOMETRY"
        except duckdb.BinderException:
            # [GLOBAL-ARC-14] Empty state fallback
            logger.warning(f"Table or Geometry missing in {source_expression}. Skipping Routing execution.")
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT NULL AS id, NULL AS theme, NULL AS type, NULL AS costing, NULL::INTEGER AS contour, NULL::BIGINT AS h3_macro, NULL AS h3_macro_str, NULL::GEOMETRY AS isochrone_geom WHERE 1=0")
            return
            
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"
        contours_sql = "[" + ", ".join(map(str, contours)) + "]"

        sql_query = f"""
        WITH source_points AS (
            SELECT id, theme, type, 
                   h3_res{macro_res}[1] AS h3_macro,
                   CAST(h3_res{macro_res}[1] AS VARCHAR) AS h3_macro_str,
                   ST_X(ST_Transform(ST_Centroid({geom_expr}), 'EPSG:3812', 'OGC:CRS84')) as lon,
                   ST_Y(ST_Transform(ST_Centroid({geom_expr}), 'EPSG:3812', 'OGC:CRS84')) as lat
            FROM {source_expression}
            WHERE h3_res{macro_res} IS NOT NULL AND array_length(h3_res{macro_res}) > 0
        ),
        unnested_contours AS (
            SELECT id, theme, type, h3_macro, h3_macro_str, lon, lat, unnest({contours_sql}) AS contour
            FROM source_points
        ),
        valhalla_api AS (
            SELECT id, theme, type, h3_macro, h3_macro_str, contour, valhalla_isochrone_geojson_udf(lon, lat, '{costing}', contour) AS geojson_str
            FROM unnested_contours
        )
        SELECT id, theme, type, '{costing}' AS costing, contour, h3_macro, h3_macro_str,
               ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson_str), 'OGC:CRS84', 'EPSG:3812'))) AS isochrone_geom
        FROM valhalla_api WHERE geojson_str IS NOT NULL;
        """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()
        count = res_cnt[0] if res_cnt else 0
        if count > 0:
            self.enforce_strict_multipart_geometry(output_table_name, "isochrone_geom", "MULTIPOLYGON")