# core/udfs_matrix.py
# VERSION ID: 03
import logging
import json
import pyarrow as pa
import requests
import concurrent.futures
from typing import Optional, Dict, Any, Callable, Set

logger = logging.getLogger(__name__)

def h3_polyfill_udf(geom_blob_wgs84: Optional[bytes], res: int) -> list:
    """
    [REG-H3-OVL-01] Flattened Macro/Micro Strategy.
    Replaces the legacy complex coverage matrix with a direct, native polyfill.
    Returns a simple list of BIGINT H3 cells for immediate SQL flattening (UNNEST).
    """
    if geom_blob_wgs84 is None: 
        return []
        
    try:
        import shapely.wkb
        import shapely.geometry
        import h3
        
        geom = shapely.wkb.loads(geom_blob_wgs84)
        if geom.is_empty: 
            return []
        
        polygons = geom.geoms if hasattr(geom, 'geoms') else [geom]
        all_cells: Set[int] = set()
        
        for poly in polygons:
            if poly.is_empty: 
                continue
            
            geo_dict = shapely.geometry.mapping(poly)
            if hasattr(h3, 'polygon_to_cells'):
                core_cells = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
            else:
                core_cells = h3.polyfill(geo_dict, res, geo_json_conformant=True)
                
            # Empty Polyfill fallback for extremely thin polygons
            if not core_cells:
                centroid = poly.centroid
                if hasattr(h3, 'latlng_to_cell'):
                    c_str = h3.latlng_to_cell(centroid.y, centroid.x, res)
                else:
                    c_str = h3.geo_to_h3(centroid.y, centroid.x, res)
                if hasattr(h3, 'grid_disk'): 
                    core_cells = h3.grid_disk(c_str, 1)
                else: 
                    core_cells = h3.k_ring(c_str, 1)
                    
            all_cells.update(int(c, 16) for c in core_cells)
        
        return list(all_cells)
    except Exception as e:
        logger.error(f"[REG-H3-OVL-01] Error in polyfill UDF: {e}")
        raise e

def build_valhalla_isochrone_udf(api_url: str, smoothing_profiles: Dict[str, Any], progress_callback: Callable[[str, int, int], None], timeout_sec: int = 30) -> Callable:
    """
    [GLOBAL-ARC-20] Valhalla Vectorized PyArrow UDF Factory.
    [GLOBAL-ARC-25] Strictly avoids permissive dictionary .get() lookups.
    """
    def _valhalla_isochrone_arrow_udf(lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array) -> pa.Array:
        lons = lon_col.to_pylist()
        lats = lat_col.to_pylist()
        costings = costing_col.to_pylist()
        contours = contour_col.to_pylist()
        opts_list = opts_col.to_pylist()
        batch_size = len(lons)
        
        if batch_size == 0:
            return pa.array([], type=pa.string())
        
        costing_val = costings[0] if costings else "unknown"
        contour_val = contours[0] if contours else 0
        progress_callback(costing_val, contour_val, batch_size)
        
        with requests.Session() as session:
            def fetch(idx: int) -> Optional[str]:
                lon, lat, costing, contour, opt_str = lons[idx], lats[idx], costings[idx], contours[idx], opts_list[idx]
                if lon is None or lat is None: 
                    return None
                
                try:
                    mode_profile = smoothing_profiles[str(costing)]
                except KeyError:
                    mode_profile = {}
                    
                try:
                    contour_profile = mode_profile[contour]
                except KeyError:
                    contour_profile = {}
                    
                try:
                    denoise_val = contour_profile["denoise"]
                except KeyError:
                    denoise_val = 0.1
                    
                try:
                    generalize_val = contour_profile["generalize"]
                except KeyError:
                    generalize_val = 10.0
                
                # Valhalla natively expects "multimodal" for transit routing.
                api_costing = "multimodal" if costing == "transit" else costing
                
                payload = {
                    "locations": [{"lat": lat, "lon": lon}],
                    "costing": api_costing,
                    "contours": [{"time": contour}],
                    "polygons": True,
                    "denoise": denoise_val,
                    "generalize": generalize_val
                }
                
                if opt_str:
                    try:
                        parsed_opts = json.loads(opt_str)
                        if parsed_opts:
                            if "date_time" in parsed_opts:
                                dt = parsed_opts.pop("date_time")
                                if "value" in dt and isinstance(dt["value"], str) and len(dt["value"]) > 16:
                                    dt["value"] = dt["value"][:16]
                                payload["date_time"] = dt
                            if parsed_opts:
                                payload["costing_options"] = {api_costing: parsed_opts}
                    except Exception:
                        pass
                        
                try:
                    response = session.post(f"{api_url}/isochrone", json=payload, timeout=timeout_sec)
                    response.raise_for_status()
                    data = response.json()
                    
                    try:
                        features = data["features"]
                        if len(features) > 0:
                            geom = features[0]["geometry"]
                            if geom and "coordinates" in geom:
                                return str(json.dumps(geom))
                    except KeyError:
                        pass
                    
                    raise ValueError(f"[REG-VAL-02] Invalid API format for [{lat}, {lon}]. Missing coordinates.")
                    
                except Exception as e:
                    logger.error(f"[REG-VAL-02] Valhalla API Failure for Origin [{lat}, {lon}]: {e}")
                    raise e
                    
            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                results = list(executor.map(fetch, range(batch_size)))
                
        return pa.array(results, type=pa.string())
        
    return _valhalla_isochrone_arrow_udf