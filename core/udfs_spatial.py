# core/udfs_spatial.py
# VERSION ID: 03
import h3
import shapely.wkb
import shapely.geometry
import logging
import duckdb
from typing import List, Optional, Set

logger = logging.getLogger(__name__)

__all__ = [
    "_segmentize_udf", 
    "_dump_points_udf", 
    "_h3_latlng_to_cell_udf", 
    "_h3_polygon_wkb_to_cells_udf", 
    "register_core_spatial_udfs"
]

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

        cells: Set[int] = set()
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

def register_core_spatial_udfs(conn: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralized registration of core spatial UDFs for DuckDB.
    """
    conn.create_function("ST_Segmentize_UDF", _segmentize_udf, [bytes, float], bytes, null_handling="special") # type: ignore
    conn.create_function("ST_DumpPoints_UDF", _dump_points_udf, [bytes], 'BLOB[]', null_handling="special") # type: ignore
    conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore
    conn.create_function("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_udf, [bytes, int], 'BIGINT[]', null_handling="special") # type: ignore