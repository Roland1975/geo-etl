# core/udfs_h3_indexing.py
# VERSION ID: 08

import logging
from typing import List, Optional, Dict, Tuple
import h3
import pyarrow as pa

from core.udfs_geom_wkb import (
    _iter_atomic_geoms,
    _h3_polygon_wkb_to_cells_udf,
    _h3_polygon_wkb_to_cells_arrow_udf,
)

logger = logging.getLogger(__name__)

_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
_CELL_TO_LATLNG = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")
_CELL_TO_PARENT = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
_CELL_TO_CHILDREN = h3.cell_to_children if hasattr(h3, "cell_to_children") else getattr(h3, "h3_to_children")
_CELL_TO_BOUNDARY = h3.cell_to_boundary if hasattr(h3, "cell_to_boundary") else getattr(h3, "h3_to_geo_boundary")

__all__ = [
    "_LATLNG_TO_CELL",
    "_CELL_TO_LATLNG",
    "_CELL_TO_PARENT",
    "_CELL_TO_CHILDREN",
    "_CELL_TO_BOUNDARY",
    "_h3_to_polygon_wkt",
    "_h3_to_polygon_wkt_arrow_udf",
    "_h3_cell_to_lat_udf",
    "_h3_cell_to_lat_arrow_udf",
    "_h3_cell_to_lng_udf",
    "_h3_cell_to_lng_arrow_udf",
    "_h3_latlng_to_cell_udf",
    "_h3_latlng_to_cell_arrow_udf",
    "_h3_to_parent_udf",
    "_h3_to_parent_arrow_udf",
    "_h3_to_children_udf",
    "_h3_to_children_arrow_udf",
    "_h3_cell_to_res15_centroid_udf",
    "_h3_cell_to_res15_centroid_arrow_udf",
    "_iter_atomic_geoms",
    "_h3_polygon_wkb_to_cells_udf",
    "_h3_polygon_wkb_to_cells_arrow_udf",
]


def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    if h3_int is None:
        return None
    try:
        boundary = _CELL_TO_BOUNDARY(hex(h3_int)[2:])
        coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception as e:
        logger.error(f"UDF Error in H3 WKT boundary generation: {e}")
        return None


def _h3_to_polygon_wkt_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.string())
    cache: Dict[int, Optional[str]] = {}
    results: List[Optional[str]] = []
    for c in cells:
        if c is None:
            results.append(None)
            continue
        c_int = int(c)
        if c_int not in cache:
            cache[c_int] = _h3_to_polygon_wkt(c_int)
        results.append(cache[c_int])
    return pa.array(results, type=pa.string())


def _h3_cell_to_lat_udf(h3_index: Optional[int]) -> float:
    if h3_index is None:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[0])
    except Exception:
        return 0.0


def _h3_cell_to_lat_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.float64())
    cache: Dict[int, float] = {}
    results: List[float] = []
    for c in cells:
        if c is None:
            results.append(0.0)
            continue
        c_int = int(c)
        if c_int not in cache:
            cache[c_int] = _h3_cell_to_lat_udf(c_int)
        results.append(cache[c_int])
    return pa.array(results, type=pa.float64())


def _h3_cell_to_lng_udf(h3_index: Optional[int]) -> float:
    if h3_index is None:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[1])
    except Exception:
        return 0.0


def _h3_cell_to_lng_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.float64())
    cache: Dict[int, float] = {}
    results: List[float] = []
    for c in cells:
        if c is None:
            results.append(0.0)
            continue
        c_int = int(c)
        if c_int not in cache:
            cache[c_int] = _h3_cell_to_lng_udf(c_int)
        results.append(cache[c_int])
    return pa.array(results, type=pa.float64())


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
    lats, lngs, ress = lat_col.to_pylist(), lng_col.to_pylist(), res_col.to_pylist()
    n = len(lats)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[Optional[int]] = []
    for i in range(n):
        lat, lng = lats[i], lngs[i]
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
        p_str = _CELL_TO_PARENT(hex(h3_index)[2:], parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception:
        return 0


def _h3_to_parent_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    cells, ress = h3_col.to_pylist(), res_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.int64())
    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    cache: Dict[Tuple[int, int], int] = {}
    results: List[int] = []
    for i, c in enumerate(cells):
        r = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if c is None or r is None:
            results.append(0)
        else:
            key = (int(c), r)
            if key not in cache:
                cache[key] = _h3_to_parent_udf(key[0], r)
            results.append(cache[key])
    return pa.array(results, type=pa.int64())


def _h3_to_children_udf(h3_index: Optional[int], child_res: int) -> List[int]:
    if h3_index is None or h3_index <= 0:
        return []
    try:
        raw_children = _CELL_TO_CHILDREN(hex(int(h3_index))[2:], int(child_res))
        return sorted(c if isinstance(c, int) else int(c, 16) for c in raw_children)
    except Exception:
        return []


def _h3_to_children_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    cells, ress = h3_col.to_pylist(), res_col.to_pylist()
    n = len(cells)
    if n == 0:
        return pa.array([], type=pa.list_(pa.int64()))
    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[List[int]] = []
    for i in range(n):
        c = cells[i]
        r = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        results.append([] if (c is None or r is None) else _h3_to_children_udf(int(c), r))
    return pa.array(results, type=pa.list_(pa.int64()))


def _h3_cell_to_res15_centroid_udf(h3_index: Optional[int]) -> Optional[int]:
    if h3_index is None:
        return None
    try:
        lat, lng = _CELL_TO_LATLNG(hex(h3_index)[2:])
        c15 = _LATLNG_TO_CELL(lat, lng, 15)
        return c15 if isinstance(c15, int) else int(c15, 16)
    except Exception:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cell_to_res15_centroid_udf for {h3_index}")
        raise


def _h3_cell_to_res15_centroid_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.int64())
    return pa.array([_h3_cell_to_res15_centroid_udf(c) for c in cells], type=pa.int64())