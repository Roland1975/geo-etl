# core/udfs_h3_indexing.py
# VERSION ID: 01

import json
import logging
from typing import List, Optional, Dict, Any, Tuple
import h3
import pyarrow as pa
import shapely.wkb
import shapely.geometry

logger = logging.getLogger(__name__)

_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
_CELL_TO_LATLNG = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")
_CELL_TO_PARENT = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")


def _h3_latlng_to_cell_udf(lat: Optional[float], lng: Optional[float], res: int) -> Optional[int]:
    if lat is None or lng is None:
        return None
    try:
        h_val = _LATLNG_TO_CELL(lat, lng, res)
        return h_val if isinstance(h_val, int) else int(h_val, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_latlng_to_cell_udf for lat {lat}, lng {lng}: {e}")
        raise e


def _h3_latlng_to_cell_arrow_udf(lat_col: pa.Array, lng_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 point indexing.
    """
    lats = lat_col.to_pylist()
    lngs = lng_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(lats)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[Optional[int]] = []

    for i in range(n):
        lat = lats[i]
        lng = lngs[i]
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if lat is None or lng is None or res_val is None:
            results.append(None)
            continue
        try:
            h_val = _LATLNG_TO_CELL(lat, lng, res_val)
            results.append(h_val if isinstance(h_val, int) else int(h_val, 16))
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Error in _h3_latlng_to_cell_udf for lat {lat}, lng {lng}: {e}")
            raise e

    return pa.array(results, type=pa.int64())


def _h3_to_parent_udf(h3_index: Optional[int], parent_res: int) -> int:
    if h3_index is None:
        return 0
    try:
        h_str = hex(h3_index)[2:]
        p_str = _CELL_TO_PARENT(h_str, parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception:
        return 0


def _h3_to_parent_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 parent resolution with batch memoization.
    """
    cells = h3_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(cells)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    cache: Dict[Tuple[int, int], int] = {}
    results: List[int] = []

    for i in range(n):
        c = cells[i]
        r = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if c is None or r is None:
            results.append(0)
            continue
        c_int = int(c)
        key = (c_int, r)
        p_int = cache.get(key)
        if p_int is None:
            try:
                h_str = hex(c_int)[2:]
                p_str = _CELL_TO_PARENT(h_str, r)
                p_int = p_str if isinstance(p_str, int) else int(p_str, 16)
            except Exception:
                p_int = 0
            cache[key] = p_int
        results.append(p_int)

    return pa.array(results, type=pa.int64())


def _h3_cell_to_res15_centroid_udf(h3_index: Optional[int]) -> Optional[int]:
    """
    [REG-VAL-04] & [REG-VAL-08] Direct mathematical H3 center to Res 15 cell conversion without WKT/GEOS overhead.
    """
    if h3_index is None:
        return None
    try:
        h_str = hex(h3_index)[2:]
        lat, lng = _CELL_TO_LATLNG(h_str)
        c15 = _LATLNG_TO_CELL(lat, lng, 15)
        return c15 if isinstance(c15, int) else int(c15, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cell_to_res15_centroid_udf for {h3_index}: {e}")
        raise e


def _h3_cell_to_res15_centroid_arrow_udf(h3_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 Res 15 mathematical centroid resolution.
    """
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.int64())

    results: List[Optional[int]] = [_h3_cell_to_res15_centroid_udf(c) for c in cells]
    return pa.array(results, type=pa.int64())


def _iter_atomic_geoms(geom: Any) -> List[Any]:
    stack = [geom]
    atomic: List[Any] = []
    while stack:
        curr = stack.pop()
        if curr is None or curr.is_empty:
            continue
        if hasattr(curr, "geoms"):
            stack.extend(curr.geoms)
        else:
            atomic.append(curr)
    return atomic


def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
    """
    [REG-GEO-04] & [REG-H3-OVL-01] Unified Binary WKB Exhaustive H3 Extractor
    (Interior Polyfill + Densified Ring/Line Vertex Tracing + Point Indexing + Centroid Fallback).
    """
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []

        step_deg = 0.00005 if res >= 10 else (0.00015 if res == 9 else 0.0005)
        cells: set[int] = set()
        atomic_geoms = _iter_atomic_geoms(geom)

        for g in atomic_geoms:
            g_type = g.geom_type

            if g_type == "Polygon":
                if g.area >= 1e-12:
                    try:
                        geo_dict = shapely.geometry.mapping(g)
                        if hasattr(h3, "polygon_to_cells"):
                            c_list = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                        else:
                            c_list = h3.polyfill(geo_dict, res, geo_json_conformant=True)  # type: ignore
                        for x in c_list:
                            cells.add(x if isinstance(x, int) else int(x, 16))
                    except Exception:
                        pass

                if hasattr(g, "exterior") and g.exterior:
                    dense_ext = g.exterior.segmentize(step_deg)
                    for coord in dense_ext.coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

                for ring in getattr(g, "interiors", []):
                    dense_ring = ring.segmentize(step_deg)
                    for coord in dense_ring.coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

            elif g_type in ("LineString", "LinearRing"):
                dense_line = g.segmentize(step_deg)
                for coord in dense_line.coords:
                    h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                    cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

            elif g_type == "Point":
                h_val = _LATLNG_TO_CELL(g.y, g.x, res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        if not cells:
            c_pt = geom.centroid
            if not c_pt.is_empty:
                h_val = _LATLNG_TO_CELL(c_pt.y, c_pt.x, res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        return list(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
        raise e


def _h3_polygon_wkb_to_cells_arrow_udf(geom_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for exhaustive WKB polygon/mixed H3 indexing.
    """
    wkbs = geom_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(wkbs)
    if n == 0:
        return pa.array([], type=pa.list_(pa.int64()))

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[List[int]] = []

    for i in range(n):
        wkb_bytes = wkbs[i]
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if wkb_bytes is None or res_val is None:
            results.append([])
        else:
            results.append(_h3_polygon_wkb_to_cells_udf(wkb_bytes, res_val))

    return pa.array(results, type=pa.list_(pa.int64()))


def _h3_polygon_to_cells_udf(geojson_str: Optional[str], res: int) -> List[int]:
    """
    [REG-GEO-04] Legacy GeoJSON H3 extractor retained for backward compatibility.
    """
    if not geojson_str:
        return []
    try:
        geom = json.loads(geojson_str)
        polygons = []
        if geom.get("type") == "Polygon":
            polygons = [geom["coordinates"]]
        elif geom.get("type") == "MultiPolygon":
            polygons = geom["coordinates"]
        else:
            return []

        cells: set[int] = set()
        for poly in polygons:
            if not poly:
                continue

            poly_geojson = {"type": "Polygon", "coordinates": poly}
            try:
                if hasattr(h3, "polygon_to_cells"):
                    c_list = h3.polygon_to_cells(poly_geojson, res)
                else:
                    c_list = h3.polyfill(poly_geojson, res)  # type: ignore

                for x in c_list:
                    cells.add(x if isinstance(x, int) else int(x, 16))
            except Exception:
                pass

            exterior_ring = poly[0]
            for lng, lat in exterior_ring:
                try:
                    c_val = _LATLNG_TO_CELL(lat, lng, res)
                    cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass

        return list(cells)
    except Exception:
        return []