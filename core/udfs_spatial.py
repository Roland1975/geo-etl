# core/udfs_spatial.py
# VERSION ID: 16
import ast
import json
import logging
import duckdb
import h3
import shapely
import shapely.wkb
import shapely.geometry
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)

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
        geoms = getattr(geom, 'geoms', [geom])
        
        for g in geoms:
            if g.geom_type in ('LineString', 'LinearRing'):
                points.extend([shapely.geometry.Point(c) for c in g.coords])
            elif g.geom_type == 'MultiLineString':
                for line in getattr(g, 'geoms', []):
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
            h_str = h3.geo_to_h3(lat, lng, res)  # type: ignore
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
        geoms_to_process = getattr(geom, 'geoms', [geom])
        
        for g in geoms_to_process:
            if g.geom_type not in ('Polygon', 'MultiPolygon'):
                continue
            
            geo_dict = shapely.geometry.mapping(g)
            if hasattr(h3, 'polygon_to_cells'):
                c = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
            else:
                c = h3.polyfill(geo_dict, res, geo_json_conformant=True)  # type: ignore
            cells.update((int(x, 16) for x in c))
        return list(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
        raise e

def _h3_cells_to_multipolygon_wkb_udf(cells: List[int]) -> Optional[bytes]:
    """
    [GLOBAL-ARC-32] Reconstitute metric footprint of H3 cells as strict WGS84 MultiPolygon.
    """
    if not cells: return None
    try:
        polys = []
        for c in cells:
            h_str = hex(c)[2:]
            if hasattr(h3, 'cell_to_boundary'):
                boundary = h3.cell_to_boundary(h_str)
            else:
                boundary = h3.h3_to_geo_boundary(h_str)  # type: ignore
                
            # Boundary comes as (lat, lng), we must emit (lng, lat) for proper WGS84 construction
            coords = [(pt[1], pt[0]) for pt in boundary]
            if coords[0] != coords[-1]: 
                coords.append(coords[0])
            polys.append(shapely.geometry.Polygon(coords))
            
        if not polys: return None
        return shapely.wkb.dumps(shapely.geometry.MultiPolygon(polys))
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cells_to_multipolygon_wkb_udf: {e}")
        raise e

def _h3_polygon_to_cells_udf(geojson_str: Optional[str], res: int) -> List[int]:
    """
    [REG-GEO-04] Extrait exhaustivement TOUTES les cellules H3 (Intérieur + Frontières).
    Correction de typage : gère dynamiquement les retours int ou str de la librairie H3.
    """
    if not geojson_str:
        return []
    try:
        geom = json.loads(geojson_str)
        polygons = []
        if geom.get('type') == 'Polygon':
            polygons = [geom['coordinates']]
        elif geom.get('type') == 'MultiPolygon':
            polygons = geom['coordinates']
        else:
            return []

        cells: set[int] = set()
        for poly in polygons:
            if not poly:
                continue
                
            # 1. Polyfill natif
            poly_geojson = {'type': 'Polygon', 'coordinates': poly}
            try:
                if hasattr(h3, 'polygon_to_cells'):
                    c_list = h3.polygon_to_cells(poly_geojson, res)
                else:
                    c_list = h3.polyfill(poly_geojson, res)  # type: ignore
                
                # Conversion sécurisée et injection directe dans le set d'entiers
                for x in c_list:
                    cells.add(x if isinstance(x, int) else int(x, 16))
            except Exception:
                pass
            
            # 2. Tracé de frontière
            exterior_ring = poly[0]
            for lng, lat in exterior_ring:
                try:
                    if hasattr(h3, 'latlng_to_cell'):
                        c_val = h3.latlng_to_cell(lat, lng, res)
                    else:
                        c_val = h3.geo_to_h3(lat, lng, res)  # type: ignore
                    
                    cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass
                    
        return list(cells)
    except Exception:
        return []

def register_core_spatial_udfs(conn: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    Centralized registration of core spatial UDFs for DuckDB.
    """
    try:
        conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special") # type: ignore
        conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special") # type: ignore
        conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore
        conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]', null_handling="special") # type: ignore
        conn.create_function("h3_cells_to_multipolygon_wkb_udf", _h3_cells_to_multipolygon_wkb_udf, ['BIGINT[]'], bytes, null_handling="special") # type: ignore
        conn.create_function("h3_polygon_to_cells_udf", _h3_polygon_to_cells_udf, ['VARCHAR', 'INTEGER'], 'BIGINT[]', null_handling="special") # type: ignore
    except duckdb.NotImplementedException:
        pass

def adaptive_hull_wkb(
    geom_wkb: Optional[bytes], 
    method: str, 
    ratio: float, 
    tolerance: float
) -> Optional[bytes]:
    """
    [REG-VAL-06] Computes the adaptive morphological hull (Convex or Concave + Smoothing)
    in metric Belgian Lambert 2008 (EPSG:3812).
    [GLOBAL-ARC-25] Zero permissive default values. All parameters must be explicitly provided.
    """
    if geom_wkb is None:
        return None
    try:
        geom = shapely.wkb.loads(geom_wkb)
        if geom.is_empty:
            return None
        
        if method.lower() == "concave" and hasattr(shapely, "concave_hull"):
            hull = shapely.concave_hull(geom, ratio=ratio)
            if tolerance > 0.0:
                hull = hull.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
        else:
            hull = geom.convex_hull
            
        return shapely.wkb.dumps(hull)
    except Exception as e:
        logger.warning(f"Failed to calculate adaptive hull: {e}")
        return None

def parse_hull_profile(config: Dict[str, Any], mode: str, contour: int) -> Dict[str, Any]:
    """
    [REG-VAL-06] Extracts the parametric hull configuration for a given transport mode and contour.
    [DAG-ARCHITECTURE] Scans the config dictionary globally for any key ending with '.isochrone_hull_profiles'
    to ensure it resolves properly regardless of the active alias name.
    [GLOBAL-ARC-25] Strict fail-fast evaluation.
    """
    raw = None
    matched_key = None
    
    # DAG Agnostic Resolution
    for k, v in config.items():
        if k.endswith(".isochrone_hull_profiles") or k == "isochrone_hull_profiles":
            raw = v
            matched_key = k
            break
            
    if raw is None:
        raise KeyError("[GLOBAL-ARC-25] Configuration key 'isochrone_hull_profiles' is missing from INI across all alias namespaces.")

    if isinstance(raw, str):
        try:
            profiles = json.loads(raw)
        except Exception:
            profiles = ast.literal_eval(raw)
    elif isinstance(raw, dict):
        profiles = raw
    else:
        raise TypeError(f"[GLOBAL-ARC-25] '{matched_key}' must be a dict or valid JSON/dict string, got {type(raw)}.")

    if mode not in profiles:
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile definition for mode '{mode}' in INI [{matched_key}].")

    mode_contours = profiles[mode]
    if not isinstance(mode_contours, dict):
        raise TypeError(f"[GLOBAL-ARC-25] Hull contours for mode '{mode}' must be a dictionary of contours.")

    if contour in mode_contours:
        profile = mode_contours[contour]
    elif str(contour) in mode_contours:
        profile = mode_contours[str(contour)]
    else:
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile definition for mode '{mode}' and contour {contour}m in INI [{matched_key}].")

    if not isinstance(profile, dict) or "method" not in profile:
        raise KeyError(f"[GLOBAL-ARC-25] Hull profile for mode '{mode}' and contour {contour}m must explicitly specify a 'method' ('convex' or 'concave').")

    return profile