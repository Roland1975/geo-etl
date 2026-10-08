# core/udfs_matrix.py
# VERSION ID: 07
import json
import logging
from typing import Callable, Any, Dict, Optional, List
import pyarrow as pa
import h3

logger = logging.getLogger(__name__)

def h3_polyfill_udf(wkb_bytes: bytes, resolution: int) -> List[int]:
    """
    [REG-H3-OVL-01] H3 Polyfill UDF for DuckDB.
    Takes a WKB geometry, converts it to GeoJSON, and uses h3.polyfill to return an array of BIGINT cell IDs.
    Gracefully handles degenerate LineStrings from collapsed isochrones by buffering them into thin polygons.
    Includes Boundary Tracing to capture cells intersecting the boundary without covering their centroid.
    """
    if wkb_bytes is None:
        return []
        
    try:
        from shapely.wkb import loads
        from shapely.geometry import mapping
        geom = loads(wkb_bytes)
        
        # [GLOBAL-ARC-27] Geometry Type Safety Filter & Degenerate Polyfill
        # If Valhalla returns a collapsed isochrone (LineString) due to trapped origins,
        # H3 polyfill cannot process it natively. We buffer it minimally to create a valid polygon
        # so that it registers at least the cells it traverses, preventing ETL crashes.
        if geom.geom_type in ["LineString", "MultiLineString"]:
            geom = geom.buffer(0.0001) # Approx 10 meters at the equator, enough to form a polygon
            
        # Re-check strict après le buffer pour éviter de passer des GeometryCollection 
        # corrompues contenant des LineStrings résiduelles au moteur H3.
        if geom.geom_type not in ["Polygon", "MultiPolygon"]:
            return []
            
        cells = set()
        geoms_to_process = getattr(geom, 'geoms', [geom])

        for g in geoms_to_process:
            if g.geom_type not in ('Polygon', 'MultiPolygon'):
                continue
                
            geo_dict = mapping(g)
            
            # 1. Polyfill natif
            try:
                if hasattr(h3, 'geo_to_h3shape'):
                    h3_shape = h3.geo_to_h3shape(geo_dict)
                    c_list = h3.polyfill(h3_shape, resolution)
                else:
                    # Pre-v4 h3-py fallback (Correction de l'erreur silencieuse)
                    c_list = h3.polyfill(geo_dict, resolution, geo_json_conformant=True) # type: ignore

                for x in c_list:
                    cells.add(x if isinstance(x, int) else int(x, 16))
            except (Exception, ValueError):
                pass
                
            # 2. Tracé de frontière (Boundary tracing) pour sécuriser l'overlap plat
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
        # Tolérance aux déchets [Option B] : on renvoie un tableau vide 
        # plutôt que de faire crasher le moteur SQL sur un UNNEST.
        return []

def build_valhalla_isochrone_udf(
    api_url: str, 
    smoothing_profiles: Dict[str, Any], 
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    timeout_sec: int = 30
) -> Callable[[pa.Array, pa.Array, pa.Array, pa.Array, pa.Array], pa.Array]:
    """
    [GLOBAL-ARC-12] Compiles the Vectorized PyArrow UDF for Valhalla HTTP Calls.
    Bypasses DuckDB's connection timeouts by implementing bounded multithreading
    with ThreadPoolExecutor, while maintaining the PyArrow Vectorized signature.
    """
    import concurrent.futures
    import requests
    
    def valhalla_isochrone_geojson_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array) -> pa.Array:
        lons = lon_col.to_pylist()
        lats = lat_col.to_pylist()
        costings = costing_col.to_pylist()
        contours = contour_col.to_pylist()
        opts = opts_col.to_pylist()
        
        results: List[Optional[str]] = [None] * len(lons)
        
        session = requests.Session()
        
        def fetch_isochrone(i: int) -> tuple[int, Optional[str]]:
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
            
            # 1. Apply Top-Level Smoothing Profiles
            if costing in smoothing_profiles and contour in smoothing_profiles[costing]:
                profile = smoothing_profiles[costing][contour]
                req_payload["denoise"] = float(profile.get("denoise", 1.0))
                req_payload["generalize"] = float(profile.get("generalize", 0.0))
                
            # 2. Inject Dynamic Routing Options (e.g. speed_factor for pedestrians) into costing_options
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
                    # DuckDB expects strict JSON strings for GEOMETRY parsing
                    return i, json.dumps(features[0]["geometry"])
                return i, None
            except Exception:
                # Silently catch Valhalla errors (e.g., origin out of routing graph bounds)
                return i, None

        # Process exactly the batch size handed by DuckDB (usually 2048 rows)
        # Using multithreading internally to prevent I/O blocking
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            future_to_idx = {executor.submit(fetch_isochrone, i): i for i in range(len(lons))}
            for future in concurrent.futures.as_completed(future_to_idx):
                i, res = future.result()
                results[i] = res
                
        # [GLOBAL-ARC-40] Strict None-check for the callback function
        if len(lons) > 0 and progress_callback is not None:
            progress_callback(costings[0] if costings else "unknown", contours[0] if contours else 0, len(lons))
            
        return pa.array(results, type=pa.string())
        
    return valhalla_isochrone_geojson_udf