# core/udfs/udfs_h3_indexing.py
# VERSION ID: 06

import logging
from typing import Dict, List, Optional, Tuple
import h3
import pyarrow as pa

from core.udfs.udfs_geom_wkb import _iter_atomic_geoms
from core.udfs.udfs_polygon_h3 import (
    _LATLNG_TO_CELL,
    _h3_polygon_wkb_to_cells_arrow_udf,
    _h3_polygon_wkb_to_cells_udf,
)

logger = logging.getLogger(__name__)

_CELL_TO_LATLNG = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")
_CELL_TO_PARENT = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
_CELL_TO_CHILDREN = h3.cell_to_children if hasattr(h3, "cell_to_children") else getattr(h3, "h3_to_children")
_CELL_TO_BOUNDARY = h3.cell_to_boundary if hasattr(h3, "cell_to_boundary") else getattr(h3, "h3_to_geo_boundary")
_GRID_DISK = h3.grid_disk if hasattr(h3, "grid_disk") else getattr(h3, "k_ring")

__all__ = [
    "_LATLNG_TO_CELL", "_CELL_TO_LATLNG", "_CELL_TO_PARENT", "_CELL_TO_CHILDREN", "_CELL_TO_BOUNDARY",
    "_h3_to_polygon_wkt", "_h3_to_polygon_wkt_arrow_udf", "_h3_cell_to_lat_udf", "_h3_cell_to_lat_arrow_udf",
    "_h3_cell_to_lng_udf", "_h3_cell_to_lng_arrow_udf", "_h3_latlng_to_cell_udf", "_h3_latlng_to_cell_arrow_udf",
    "_h3_to_parent_udf", "_h3_to_parent_arrow_udf", "_h3_to_children_udf", "_h3_to_children_arrow_udf",
    "_h3_grid_disk_udf", "_h3_grid_disk_arrow_udf",
    "_iter_atomic_geoms", "_h3_polygon_wkb_to_cells_udf", "_h3_polygon_wkb_to_cells_arrow_udf",
]


def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    if h3_int is None or h3_int <= 0:
        return None
    try:
        coords = [f"{pt[1]} {pt[0]}" for pt in _CELL_TO_BOUNDARY(hex(h3_int)[2:])]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 polygon WKT for {h3_int}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 polygon WKT for {h3_int}: {e}") from e


def _h3_to_polygon_wkt_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cache: Dict[int, Optional[str]] = {}
    return pa.array([None if c is None else cache.setdefault(int(c), _h3_to_polygon_wkt(int(c))) for c in h3_col.to_pylist()], type=pa.string())


def _h3_cell_to_lat_udf(h3_index: Optional[int]) -> float:
    if h3_index is None or h3_index <= 0:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[0])
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 lat for {h3_index}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 lat for {h3_index}: {e}") from e


def _h3_cell_to_lat_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cache: Dict[int, float] = {}
    return pa.array([0.0 if c is None else cache.setdefault(int(c), _h3_cell_to_lat_udf(int(c))) for c in h3_col.to_pylist()], type=pa.float64())


def _h3_cell_to_lng_udf(h3_index: Optional[int]) -> float:
    if h3_index is None or h3_index <= 0:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[1])
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 lng for {h3_index}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 lng for {h3_index}: {e}") from e


def _h3_cell_to_lng_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cache: Dict[int, float] = {}
    return pa.array([0.0 if c is None else cache.setdefault(int(c), _h3_cell_to_lng_udf(int(c))) for c in h3_col.to_pylist()], type=pa.float64())


def _h3_latlng_to_cell_udf(lat: Optional[float], lng: Optional[float], res: int) -> Optional[int]:
    if lat is None or lng is None:
        return None
    h_val = _LATLNG_TO_CELL(lat, lng, res)
    return h_val if isinstance(h_val, int) else int(h_val, 16)


def _h3_latlng_to_cell_arrow_udf(lat_col: pa.Array, lng_col: pa.Array, res_col: pa.Array) -> pa.Array:
    lats, lngs, ress = lat_col.to_pylist(), lng_col.to_pylist(), res_col.to_pylist()
    s_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    return pa.array([
        _h3_latlng_to_cell_udf(lats[i], lngs[i], s_res if s_res is not None else int(ress[i]))
        if (lats[i] is not None and lngs[i] is not None and (s_res is not None or ress[i] is not None)) else None
        for i in range(len(lats))
    ], type=pa.int64())


def _h3_to_parent_udf(h3_index: Optional[int], parent_res: int) -> int:
    if h3_index is None or h3_index <= 0:
        return 0
    try:
        p_str = _CELL_TO_PARENT(hex(h3_index)[2:], parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 parent for {h3_index}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 parent for {h3_index}: {e}") from e


def _h3_to_parent_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    cells, ress = h3_col.to_pylist(), res_col.to_pylist()
    s_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    cache: Dict[Tuple[int, int], int] = {}
    return pa.array([
        0 if (c is None or (s_res is None and ress[i] is None))
        else cache.setdefault((int(c), s_res if s_res is not None else int(ress[i])), _h3_to_parent_udf(int(c), s_res if s_res is not None else int(ress[i])))
        for i, c in enumerate(cells)
    ], type=pa.int64())


def _h3_to_children_udf(h3_index: Optional[int], child_res: int) -> List[int]:
    if h3_index is None or h3_index <= 0:
        return []
    try:
        return sorted(c if isinstance(c, int) else int(c, 16) for c in _CELL_TO_CHILDREN(hex(int(h3_index))[2:], int(child_res)))
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 children for {h3_index}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 children for {h3_index}: {e}") from e


def _h3_to_children_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    cells, ress = h3_col.to_pylist(), res_col.to_pylist()
    s_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    return pa.array([
        [] if (c is None or (s_res is None and ress[i] is None))
        else _h3_to_children_udf(int(c), s_res if s_res is not None else int(ress[i]))
        for i, c in enumerate(cells)
    ], type=pa.list_(pa.int64()))


def _h3_grid_disk_udf(h3_index: Optional[int], k: int) -> List[int]:
    if h3_index is None or h3_index <= 0:
        return []
    try:
        return sorted(c if isinstance(c, int) else int(c, 16) for c in _GRID_DISK(hex(int(h3_index))[2:], int(k)))
    except Exception:
        return [int(h3_index)]


def _h3_grid_disk_arrow_udf(h3_col: pa.Array, k_col: pa.Array) -> pa.Array:
    cells, ks = h3_col.to_pylist(), k_col.to_pylist()
    s_k = int(ks[0]) if len(ks) == 1 and ks[0] is not None else None
    cache: Dict[Tuple[int, int], List[int]] = {}
    return pa.array([
        [] if (c is None or (s_k is None and ks[i] is None))
        else cache.setdefault((int(c), s_k if s_k is not None else int(ks[i])), _h3_grid_disk_udf(int(c), s_k if s_k is not None else int(ks[i])))
        for i, c in enumerate(cells)
    ], type=pa.list_(pa.int64()))