# core/logic_step_4.py
import duckdb
import requests
import json
import logging
import psutil
import threading
import pyarrow as pa
import concurrent.futures
from typing import List

logger = logging.getLogger(__name__)

class Step4ValhallaProcessor:
    """
    [REG-VAL-02] Core logic for Valhalla Isochrone Analytics.
    [OBJ-01] Answers complex spatial questions combining POI, Transport Mode, and Time.
    Handles dynamic reprojection CRS:3812 -> CRS:4326 -> CRS:3812.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, api_url: str = "http://localhost:8002", smoothing_profiles: dict = None):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bind the class instance to the provided DuckDB connection, routing API target, and smoothing configurations.
        2. Force-load required geospatial extensions.
        3. Initialize thread-safe locking properties and memory variables for monitoring.
        4. Register the Python Arrow UDF into DuckDB.
        """
        # 1. Bind the class instance to the provided DuckDB connection, routing API target, and smoothing configurations.
        self.conn = conn
        self.api_url = api_url
        # [REG-VAL-03] Assign dynamic smoothing dict mapping
        self.smoothing_profiles = smoothing_profiles or {}
        
        # 2. Force-load required geospatial extensions.
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        
        # 3. Initialize thread-safe locking properties and memory variables for monitoring.
        self.total_calls = 0
        self.processed_calls = 0
        self.peak_memory_mb = 0.0
        self.lock = threading.Lock()
        
        # 4. Register the Python Arrow UDF into DuckDB.
        self._register_udfs()

    def _update_progress(self, costing: str, batch_size: int = 1):
        """
        [GLOBAL-ARC-18] [GLOBAL-ARC-19] Thread-safe progress and memory tracking.
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Acquire threading lock to prevent variable race conditions.
        2. Increment the processed calls counter by the size of the Arrow batch.
        3. Probe system for current Resident Set Size (RSS) memory.
        4. Adjust peak memory property if current utilization exceeds historical maximum.
        5. Log progression formatted as percentage every 10% interval.
        """
        # 1. Acquire threading lock to prevent variable race conditions.
        with self.lock:
            # 2. Increment the processed calls counter by the size of the Arrow batch.
            self.processed_calls += batch_size
            # 3. Probe system for current Resident Set Size (RSS) memory.
            current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
            
            # 4. Adjust peak memory property if current utilization exceeds historical maximum.
            if current_mem > self.peak_memory_mb:
                self.peak_memory_mb = current_mem
            
            # 5. Log progression formatted as percentage every 10% interval.
            if self.total_calls > 0:
                interval = max(1, self.total_calls // 10)
                if self.processed_calls % interval == 0 or self.processed_calls >= self.total_calls:
                    pct = min((self.processed_calls / self.total_calls) * 100, 100)
                    logger.info(f"   ⏳ [{costing.upper()}] Routing Progress: {self.processed_calls}/{self.total_calls} ({pct:.0f}%) | RAM: {current_mem:.1f} MB")

    def _register_udfs(self):
        """
        [GLOBAL-ARC-16] UDF Extensibility via PyArrow integration.
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Define nested Python Arrow UDF to process data in blocks (`[GLOBAL-ARC-20]`).
        2. Unpack PyArrow column arrays into standard Python lists.
        3. Trigger thread-safe internal progress tracking natively using the batch size.
        4. Establish a persistent `requests.Session()` to reuse TCP sockets (`[GLOBAL-ARC-21]`).
        5. Define a worker function (`fetch`) that dynamically extracts smoothing params and executes the POST request.
        6. Distribute the array workload across a ThreadPoolExecutor for HTTP Concurrency (`[GLOBAL-ARC-21]`).
        7. Evaluate thread outputs: raise trapped ValueErrors or return valid GeoJSON strings.
        8. Repackage the output list as a PyArrow Array and return it to DuckDB.
        9. Register the UDF using `type="arrow"`, `side_effects=True`, and `null_handling="special"`.
        """
        
        # 1. Define nested Python Arrow UDF to process data in blocks ([GLOBAL-ARC-20]).
        def _valhalla_isochrone_arrow_udf(lon_col, lat_col, costing_col, contour_col):
            # 2. Unpack PyArrow column arrays into standard Python lists.
            lons = lon_col.to_pylist()
            lats = lat_col.to_pylist()
            costings = costing_col.to_pylist()
            contours = contour_col.to_pylist()
            batch_size = len(lons)
            
            if batch_size == 0:
                return pa.array([], type=pa.string())
            
            # 3. Trigger thread-safe internal progress tracking natively using the batch size.
            costing_val = costings[0] if costings else "unknown"
            self._update_progress(costing_val, batch_size)
            
            # 4. Establish a persistent `requests.Session()` to reuse TCP sockets ([GLOBAL-ARC-21]).
            with requests.Session() as session:
                
                # 5. Define a worker function (`fetch`) that dynamically extracts smoothing params and executes the POST request.
                def fetch(idx):
                    lon, lat, costing, contour = lons[idx], lats[idx], costings[idx], contours[idx]
                    if lon is None or lat is None: return None
                    
                    # [REG-VAL-03] Extract Dynamic Smoothing Parameters based on Matrix (Mode x Contour)
                    mode_profile = self.smoothing_profiles.get(costing, {})
                    contour_profile = mode_profile.get(contour, {})
                    denoise_val = contour_profile.get("denoise", 0.1)     # Default safety fallback
                    generalize_val = contour_profile.get("generalize", 10.0) # Default safety fallback
                    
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
                                return json.dumps(geom)
                        
                        # 7. Evaluate thread outputs: raise trapped ValueErrors for corrupted layouts.
                        raise ValueError(f"[REG-VAL-02] Invalid Valhalla API response format for [{lat}, {lon}]. Missing valid geometry coordinates.")
                        
                    except ValueError as ve:
                        raise ve
                    except requests.exceptions.RequestException as e:
                        logger.warning(f"[REG-VAL-02] Valhalla API Connection Failure for Origin [{lat}, {lon}]: {e}")
                        return None
                        
                # 6. Distribute the array workload across a ThreadPoolExecutor for HTTP Concurrency ([GLOBAL-ARC-21]).
                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                    results = list(executor.map(fetch, range(batch_size)))
                    
            # 8. Repackage the output list as a PyArrow Array and return it to DuckDB.
            return pa.array(results, type=pa.string())

        # 9. Register the UDF using `type="arrow"`, `side_effects=True`, and `null_handling="special"`.
        self.conn.create_function(
            "valhalla_isochrone_geojson_udf", 
            _valhalla_isochrone_arrow_udf, 
            [float, float, str, int], 
            str,
            type="arrow",
            side_effects=True,          # [GLOBAL-ARC-16] Prevent optimizer double execution
            null_handling="special"     # [GLOBAL-ARC-14] Allow UDF to return NULL safely without crashing DuckDB
        )

    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """
        [GLOBAL-ARC-10] Enforces strict geometric data contracts (MULTIPOLYGON for isochrones).
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Query distinct geometry types emitted by Valhalla routing logic.
        2. Standardize WKB integer maps into readable types.
        3. Explode with tagged ValueError if the Valhalla GeoJSON conversion fails to adhere to the MULTIPOLYGON contract.
        """
        if expected_type.upper() == "GEOMETRY": 
            return
        
        # 1. Query distinct geometry types emitted by Valhalla routing logic.
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: 
            return
        
        # 2. Standardize WKB integer maps into readable types.
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        # 3. Explode with tagged ValueError if the Valhalla GeoJSON conversion fails to adhere to the MULTIPOLYGON contract.
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def process_isochrones(self, source_expression: str, output_table_name: str, costing: str, contours: List[int]) -> None:
        """
        [CTX-01] Pipeline orchestrator for Step 4.
        Extracts centroids, fetches isochrone GeoJSON via UDF, and stores as Lambert 2008 MULTIPOLYGON.
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Pre-calculate operations count (POIs * contours) safely to scale the memory progress bar.
        2. Perform dynamic introspection on input metadata to enforce BLOB/GEOMETRY resilience.
        3. Compile deeply nested CTE processing sequential logic: Reprojection, Unnesting, HTTP UDF execution.
        4. Finalize CTE wrapping Valhalla GeoJSON string back into robust EPSG:3812 geometries.
        5. Execute table creation query.
        6. Enforce empty state resilience testing and final architectural MULTIPOLYGON compliance checks.
        """
        # 1. Pre-calculate operations count (POIs * contours) safely to scale the memory progress bar.
        # [GLOBAL-ARC-19] Pre-calculate the total number of operations expected for the progress bar
        try:
            poi_count = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()[0]
            self.total_calls = poi_count * len(contours)
            self.processed_calls = 0
        except Exception:
            self.total_calls = 0

        # 2. Perform dynamic introspection on input metadata to enforce BLOB/GEOMETRY resilience.
        # [GLOBAL-ARC-13] Dynamic Parquet Hydration via Python Introspection
        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT geometry FROM {source_expression}").fetchone()
            col_type = desc_info[1].upper() if desc_info else "GEOMETRY"
        except Exception:
            col_type = "GEOMETRY"
            
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"

        contours_sql = "[" + ", ".join(map(str, contours)) + "]"

        # 3. Compile deeply nested CTE processing sequential logic: Reprojection, Unnesting, HTTP UDF execution.
        # [FIX] Forcing OGC:CRS84 to strictly avoid X/Y inversion bugs with PROJ during Lat/Lon extraction
        sql_query = f"""
        WITH source_points AS (
            SELECT id, 
                   ST_X(ST_Transform(ST_Centroid({geom_expr}), 'EPSG:3812', 'OGC:CRS84')) as lon,
                   ST_Y(ST_Transform(ST_Centroid({geom_expr}), 'EPSG:3812', 'OGC:CRS84')) as lat
            FROM {source_expression}
        ),
        unnested_contours AS (
            SELECT id, lon, lat, unnest({contours_sql}) AS contour
            FROM source_points
        ),
        valhalla_api AS (
            SELECT id, contour, valhalla_isochrone_geojson_udf(lon, lat, '{costing}', contour) AS geojson_str
            FROM unnested_contours
        )
        SELECT id, '{costing}' AS costing, contour,
               ST_Multi(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson_str), 'OGC:CRS84', 'EPSG:3812'))) AS isochrone_geom
        FROM valhalla_api WHERE geojson_str IS NOT NULL;
        """
        # 5. Execute table creation query.
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        # 6. Enforce empty state resilience testing and final architectural MULTIPOLYGON compliance checks.
        # [GLOBAL-ARC-14] Empty State Resilience Validation
        count = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()[0]
        if count > 0:
            self.enforce_strict_multipart_geometry(output_table_name, "isochrone_geom", "MULTIPOLYGON")