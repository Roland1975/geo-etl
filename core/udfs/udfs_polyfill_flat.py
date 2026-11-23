# core/udfs/udfs_polyfill_flat.py

import logging
from typing import Any, Dict, List, Optional, Tuple
import h3
import h3.api.basic_int as h3_int
import pyarrow as pa
import shapely.geometry
import shapely.wkb

from core.udfs.udfs_h3_indexing import _LATLNG_TO_CELL, _iter_atomic_geoms
from core.udfs.udfs_polygon_h3 import _polyfill_valid_polygon

logger = logging.getLogger(__name__)
_PARENT_FN = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")


def _h3_int_to_parent(h3_index: int, parent_res: int) -> int:
    if h3_index <= 0:
        return 0
    try:
        p_str = _PARENT_FN(hex(h3_index)[2:], parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed H3 parent lookup for {h3_index}: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed H3 parent lookup for {h3_index}: {e}") from e


def h3_polyfill_udf(wkb_bytes: Optional[bytes], resolution: int) -> List[int]:
    """[REG-H3-OVL-01] Pure geometric H3 Polyfill + Boundary Tracing helper."""
    if wkb_bytes is None:
        return []
    try:
        geom = shapely.wkb.loads(wkb_bytes)
        if geom.is_empty:
            return []
        if geom.geom_type in ("LineString", "MultiLineString"):
            geom = geom.buffer(0.0001)

        step_deg = 0.00005 if resolution >= 10 else (0.00015 if resolution == 9 else 0.0005)
        cells: set[int] = set()

        def _add_coords(coords: Any) -> None:
            for coord in coords:
                c_val = _LATLNG_TO_CELL(coord[1], coord[0], resolution)
                cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))

        for g in _iter_atomic_geoms(geom):
            gt = g.geom_type
            if gt == "Polygon":
                cells.update(_polyfill_valid_polygon(g, resolution))
                if getattr(g, "exterior", None):
                    _add_coords(g.exterior.segmentize(step_deg).coords)
                for ring in getattr(g, "interiors", []):
                    _add_coords(ring.segmentize(step_deg).coords)
            elif gt in ("LineString", "LinearRing"):
                _add_coords(g.segmentize(step_deg).coords)
            elif gt == "Point":
                _add_coords([(g.x, g.y)])

        if not cells and not geom.centroid.is_empty:
            _add_coords([(geom.centroid.x, geom.centroid.y)])
        return sorted(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in h3_polyfill_udf: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Error in h3_polyfill_udf: {e}") from e


def polyfill_wkb_to_flat_arrow_table(arrow_batch: pa.Table, target_res: int, parent_res: int) -> pa.Table:
    """[GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-Copy Flat Relational PyArrow Transformer for Isochrones."""
    out_schema = pa.schema([
        pa.field("origin_h3_cell", pa.int64()), pa.field("costing", pa.string()), pa.field("contour", pa.int32()),
        pa.field("isochrone_h3_cell", pa.int64()), pa.field("parent_h3_cell", pa.int64()),
    ])
    if arrow_batch.num_rows == 0:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    orig_col = "origin_h3_cell" if "origin_h3_cell" in arrow_batch.column_names else "origin_h3_res10"
    origins, costings = arrow_batch.column(orig_col).to_pylist(), arrow_batch.column("costing").to_pylist()
    contours, wkbs = arrow_batch.column("contour").to_pylist(), arrow_batch.column("geom_wkb_wgs84").to_pylist()
    f_orig, f_cost, f_cont, f_cell, f_par = [], [], [], [], []
    p_cache: Dict[int, int] = {}

    for i, (orig, wkb) in enumerate(zip(origins, wkbs)):
        if orig is None or wkb is None:
            continue
        for c in h3_polyfill_udf(wkb, target_res):
            f_orig.append(int(orig))
            f_cost.append(str(costings[i]))
            f_cont.append(int(contours[i]))
            f_cell.append(c)
            f_par.append(p_cache.setdefault(c, _h3_int_to_parent(c, parent_res)))

    return pa.Table.from_arrays(
        [pa.array(f_orig, type=pa.int64()), pa.array(f_cost, type=pa.string()), pa.array(f_cont, type=pa.int32()),
         pa.array(f_cell, type=pa.int64()), pa.array(f_par, type=pa.int64())],
        schema=out_schema,
    )


def polyfill_divisions_to_flat_arrow_table(arrow_batch: pa.Table, target_res: int, parent_res: int) -> pa.Table:
    """[GLOBAL-ARC-33], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Flat H3 Bridge Transformer for Divisions."""
    out_schema = pa.schema([
        pa.field("h3_cell", pa.int64()), pa.field("parent_h3_cell", pa.int64()), pa.field("hierarchy_level", pa.int32()),
        pa.field("division_id", pa.string()), pa.field("parent_division_id", pa.string()), pa.field("subtype", pa.string()),
        pa.field("name", pa.string()), pa.field("name_fr", pa.string()), pa.field("name_nl", pa.string()),
    ])
    if arrow_batch.num_rows == 0:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    cols = {k: arrow_batch.column(k).to_pylist() for k in ("division_id", "parent_division_id", "hierarchy_level", "subtype", "name", "name_fr", "name_nl", "geom_wkb_wgs84")}
    f_cell, f_par, f_lvl, f_id, f_pid, f_sub, f_nm, f_fr, f_nl = [], [], [], [], [], [], [], [], []
    p_cache: Dict[int, int] = {}

    for i, d_raw in enumerate(cols["division_id"]):
        if d_raw is None or cols["geom_wkb_wgs84"][i] is None:
            continue
        for c in h3_polyfill_udf(cols["geom_wkb_wgs84"][i], target_res):
            f_cell.append(c)
            f_par.append(p_cache.setdefault(c, _h3_int_to_parent(c, parent_res)))
            f_lvl.append(int(cols["hierarchy_level"][i]))
            f_id.append(str(d_raw))
            f_pid.append(str(cols["parent_division_id"][i]) if cols["parent_division_id"][i] is not None else None)
            f_sub.append(str(cols["subtype"][i]))
            f_nm.append(str(cols["name"][i]) if cols["name"][i] is not None else None)
            f_fr.append(str(cols["name_fr"][i]) if cols["name_fr"][i] is not None else None)
            f_nl.append(str(cols["name_nl"][i]) if cols["name_nl"][i] is not None else None)

    return pa.Table.from_arrays(
        [pa.array(f_cell, type=pa.int64()), pa.array(f_par, type=pa.int64()), pa.array(f_lvl, type=pa.int32()),
         pa.array(f_id, type=pa.string()), pa.array(f_pid, type=pa.string()), pa.array(f_sub, type=pa.string()),
         pa.array(f_nm, type=pa.string()), pa.array(f_fr, type=pa.string()), pa.array(f_nl, type=pa.string())],
        schema=out_schema,
    )


def expand_h3_grid_rings_to_flat_arrow_table(
    cells: List[int], k: int, include_center: bool = True
) -> pa.Table:
    """[GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-UNNEST Flat H3 Grid Ring Expansion Transformer."""
    out_schema = pa.schema([
        pa.field("center_cell", pa.int64()),
        pa.field("neighbor_cell", pa.int64()),
        pa.field("ring_dist", pa.int8()),
    ])
    if not cells:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    f_center: List[int] = []
    f_nbr: List[int] = []
    f_dist: List[int] = []
    for raw_c in cells:
        c = int(raw_c)
        if c <= 0:
            continue
        if include_center:
            f_center.append(c)
            f_nbr.append(c)
            f_dist.append(0)
        for d in range(1, k + 1):
            for nbr in h3_int.grid_ring(c, d):
                f_center.append(c)
                f_nbr.append(int(nbr))
                f_dist.append(d)

    return pa.Table.from_arrays(
        [
            pa.array(f_center, type=pa.int64()),
            pa.array(f_nbr, type=pa.int64()),
            pa.array(f_dist, type=pa.int8()),
        ],
        schema=out_schema,
    )


def compute_h3_center_child_grid_dist_arrow_table(
    pairs: List[Tuple[int, int, int]]
) -> pa.Table:
    """[GLOBAL-ARC-45] & [GLOBAL-ARC-49] Computes center_r11 and ring_dist_r11 for (elected_cell_h3, elected_h3_res, origin_res11)."""
    out_schema = pa.schema([
        pa.field("elected_cell_h3", pa.int64()),
        pa.field("elected_h3_res", pa.int16()),
        pa.field("origin_res11", pa.int64()),
        pa.field("center_r11", pa.int64()),
        pa.field("ring_dist_r11", pa.int16()),
    ])
    if not pairs:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    f_cell, f_res, f_orig, f_center, f_dist = [], [], [], [], []
    for raw_cell, raw_res, raw_orig in pairs:
        c_val, r_val, o_val = int(raw_cell), int(raw_res), int(raw_orig)
        center_r11 = c_val if r_val == 11 else int(h3_int.cell_to_center_child(c_val, 11))
        if o_val <= 0:
            dist_r11 = 99
        else:
            try:
                dist_r11 = int(h3_int.grid_distance(o_val, center_r11))
            except (h3.H3BaseException, ValueError):
                dist_r11 = 99
        f_cell.append(c_val)
        f_res.append(r_val)
        f_orig.append(o_val)
        f_center.append(center_r11)
        f_dist.append(dist_r11)

    return pa.Table.from_arrays(
        [
            pa.array(f_cell, type=pa.int64()),
            pa.array(f_res, type=pa.int16()),
            pa.array(f_orig, type=pa.int64()),
            pa.array(f_center, type=pa.int64()),
            pa.array(f_dist, type=pa.int16()),
        ],
        schema=out_schema,
    )
