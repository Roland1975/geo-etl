# core/udfs_matrix.py
# VERSION ID: 11
import json
import logging
from typing import Callable, Any, Dict, Optional, List
import pyarrow as pa
import h3
import shapely.geometry
import shapely.wkb

logger = logging.getLogger(__name__)

def h3_polyfill_udf(wkb_bytes: bytes, resolution: int) -> List[int]:
    """
    [REG-H3-OVL-01] H3 Polyfill UDF for DuckDB.
    """
    if wkb_bytes is None: return []
    try:
        geom = shapely.wkb.loads(wkb_bytes)
        if geom.geom_type in ["LineString", "MultiLineString"]:
            geom = geom.buffer(0.0001)
        if geom.geom_type not in ["Polygon", "MultiPolygon"]:
            return []
            
        cells = set()
        geoms_to_process = getattr(geom, 'geoms', [geom])

        for g in geoms_to_process:
            if g.geom_type not in ('Polygon', 'MultiPolygon'): continue
            geo_dict = shapely.geometry.mapping(g)
            
            try:
                if hasattr(h3, 'geo_to_h3shape'):
                    h3_shape = h3.geo_to_h3shape(geo_dict)
                    c_list = h3.polyfill(h3_shape, resolution)
                else:
                    c_list = h3.polyfill(geo_dict, resolution, geo_json_conformant=True) # type: ignore

                for x in c_list: cells.add(x if isinstance(x, int) else int(x, 16))
            except (Exception, ValueError):
                pass
                
            try:
                if hasattr(g, 'exterior') and g.exterior:
                    for lng, lat in g.exterior.coords:
                        if hasattr(h3, 'latlng_to_cell'):
                            c_val = h3.latlng_to_cell(lat, lng, resolution)
                        else:
                            c_val = h3.geo_to_h3(lat, lng, resolution) # type: ignore
                        cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
            except Exception:
                pass
                
        return list(cells)
    except Exception:
        return []

def build_valhalla_isochrone_udf(
    api_url: str, 
    smoothing_profiles: Dict[str, Any], 
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    timeout_sec: int = 30,
    concurrency: int = 16
) -> Callable[[pa.Array, pa.Array, pa.Array, pa.Array, pa.Array], pa.Array]:
    """
    [GLOBAL-ARC-12] Vectorized PyArrow UDF for Valhalla HTTP Calls.
    [GLOBAL-ARC-23] Anti-OOM: Intercepts the GeoJSON from Valhalla and instantly converts it
    to binary WKB using Shapely. Returns pa.binary() to DuckDB.
    Re-introduces safe ThreadPoolExecutor scoped exclusively per PyArrow chunk to saturate Network I/O.
    """
    import concurrent.futures
    import requests
    from requests.adapters import HTTPAdapter
    
    def valhalla_isochrone_wkb_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array) -> pa.Array:
        lons = lon_col.to_pylist()
        lats = lat_col.to_pylist()
        costings = costing_col.to_pylist()
        contours = contour_col.to_pylist()
        opts = opts_col.to_pylist()
        
        results: List[Optional[bytes]] = [None] * len(lons)
        
        session = requests.Session()
        # Fix urllib3 connection pool warning by matching maxsize to our concurrency level
        adapter = HTTPAdapter(pool_connections=concurrency, pool_maxsize=concurrency)
        session.mount('http://', adapter)
        session.mount('https://', adapter)
        
        def fetch_isochrone(i: int) -> tuple[int, Optional[bytes]]:
            lon = lons[i]
            lat = lats[i]
            costing = costings[i]
            contour = contours[i]
            opt_str = opts[i]
            
            if lon is None or lat is None or costing is None or contour is None:
                return i, None
                
            custom_opts = {}
            if opt_str:
                try:
                    custom_opts = json.loads(opt_str)
                except Exception:
                    pass
            
            req_payload: Dict[str, Any] = {
                "locations": [{"lat": lat, "lon": lon}],
                "costing": costing,
                "contours": [{"time": contour}],
                "polygons": True
            }
            
            if costing in smoothing_profiles and contour in smoothing_profiles[costing]:
                profile = smoothing_profiles[costing][contour]
                req_payload["denoise"] = float(profile.get("denoise", 1.0))
                req_payload["generalize"] = float(profile.get("generalize", 0.0))
                
            if custom_opts:
                if "costing_options" not in req_payload:
                    req_payload["costing_options"] = {costing: {}}
                elif costing not in req_payload["costing_options"]:
                    req_payload["costing_options"][costing] = {}
                    
                for k, v in custom_opts.items():
                    req_payload["costing_options"][costing][k] = v
                
            try:
                response = session.post(f"{api_url}/isochrone", json=req_payload, timeout=timeout_sec)
                response.raise_for_status()
                data = response.json()
                features = data.get("features", [])
                if features:
                    geom_shape = shapely.geometry.shape(features[0]["geometry"])
                    return i, shapely.wkb.dumps(geom_shape)
                return i, None
            except Exception:
                return i, None

        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as executor:
            future_to_idx = {executor.submit(fetch_isochrone, i): i for i in range(len(lons))}
            for future in concurrent.futures.as_completed(future_to_idx):
                i, res = future.result()
                results[i] = res
                
        if len(lons) > 0 and progress_callback is not None:
            progress_callback(costings[0] if costings else "unknown", contours[0] if contours else 0, len(lons))
            
        session.close()
        return pa.array(results, type=pa.binary())
        
    return valhalla_isochrone_wkb_udf