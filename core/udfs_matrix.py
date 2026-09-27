# core/udfs_matrix.py
# VERSION ID: UDF42
import logging
import json
import pyarrow as pa
import requests
import concurrent.futures
from typing import Optional, Dict, Any, Callable

logger = logging.getLogger(__name__)

def h3_coverage_matrix_udf(geom_blob_wgs84: Optional[bytes], res: int) -> dict:
    """
    [REG-H3-OVL-01] Broad/Narrow Phase Coverage Matrix Evaluator
    Extracted from logic_step_4.py for Token-Driven Refactoring.
    """
    if geom_blob_wgs84 is None: 
        return {'cells': [], 'overlap': []}
        
    try:
        import shapely.wkb
        import shapely.geometry
        import h3
        
        geom = shapely.wkb.loads(geom_blob_wgs84)
        if geom.is_empty: 
            return {'cells': [], 'overlap': []}
        
        polygons = geom.geoms if hasattr(geom, 'geoms') else [geom]
        all_cells = []
        all_overlaps = []
        
        def get_cell_geom(h: str) -> shapely.geometry.Polygon:
            if hasattr(h3, 'cell_to_boundary'): 
                boundary = h3.cell_to_boundary(h)
            else: 
                boundary = h3.h3_to_geo_boundary(h)
            # Convert (lat, lng) to (lng, lat)
            coords = [(pt[1], pt[0]) for pt in boundary] 
            if coords[0] != coords[-1]: 
                coords.append(coords[0])
            return shapely.geometry.Polygon(coords)

        for poly in polygons:
            if poly.is_empty: 
                continue
            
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
                if hasattr(h3, 'grid_disk'): 
                    ring = h3.grid_disk(c_str, 1)
                else: 
                    ring = h3.k_ring(c_str, 1)
                fringe_cells_set.update(ring)
            else:
                # Narrow Phase: K-Ring 1 Border computation
                for c in core_cells_set:
                    if hasattr(h3, 'grid_disk'): 
                        ring = h3.grid_disk(c, 1)
                    else: 
                        ring = h3.k_ring(c, 1)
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

def build_valhalla_isochrone_udf(api_url: str, smoothing_profiles: Dict[str, Any], progress_callback: Callable[[str, int, int], None]) -> Callable:
    """
    [GLOBAL-ARC-20] Valhalla Vectorized PyArrow UDF Factory.
    Injects class context dependencies natively into the UDF scope.
    """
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
        progress_callback(costing_val, contour_val, batch_size)
        
        with requests.Session() as session:
            def fetch(idx: int) -> Optional[str]:
                lon, lat, costing, contour = lons[idx], lats[idx], costings[idx], contours[idx]
                if lon is None or lat is None: 
                    return None
                
                mode_profile = smoothing_profiles.get(str(costing), {})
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
                    response = session.post(f"{api_url}/isochrone", json=payload, timeout=30)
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
        
    return _valhalla_isochrone_arrow_udf