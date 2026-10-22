# core/udfs_polyfill_flat.py
# VERSION ID: 05

import logging
from typing import Dict, Optional, List
import pyarrow as pa
import h3
import shapely.geometry
import shapely.wkb

from core.udfs_h3_indexing import _LATLNG_TO_CELL, _iter_atomic_geoms

logger = logging.getLogger(__name__)


def _h3_int_to_parent(h3_index: int, parent_res: int) -> int:
    try:
        h_str = hex(h3_index)[2:]
        p_str = h3.cell_to_parent(h_str, parent_res) if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")(h_str, parent_res)
        return int(p_str, 16)
    except Exception:
        return 0


def h3_polyfill_udf(wkb_bytes: Optional[bytes], resolution: int) -> List[int]:
    """
    [REG-H3-OVL-01] Pure geometric H3 Polyfill + Boundary Tracing helper.
    Recursively unpacks GeometryCollections/MultiPolygons, densifies exterior/interior rings,
    and falls back to centroid indexing so no non-empty geometry drops to 0 cells.
    """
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

        for g in _iter_atomic_geoms(geom):
            g_type = g.geom_type
            if g_type == "Polygon":
                geo_dict = shapely.geometry.mapping(g)
                try:
                    if hasattr(h3, "geo_to_h3shape") and hasattr(h3, "polygon_to_cells"):
                        c_list = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), resolution)
                    elif hasattr(h3, "geo_to_h3shape"):
                        c_list = h3.polyfill(h3.geo_to_h3shape(geo_dict), resolution)
                    else:
                        c_list = h3.polyfill(geo_dict, resolution, geo_json_conformant=True)  # type: ignore
                    for x in c_list:
                        cells.add(x if isinstance(x, int) else int(x, 16))
                except (Exception, ValueError):
                    pass
                try:
                    if hasattr(g, "exterior") and g.exterior:
                        for coord in g.exterior.segmentize(step_deg).coords:
                            c_val = _LATLNG_TO_CELL(coord[1], coord[0], resolution)
                            cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                    for ring in getattr(g, "interiors", []):
                        for coord in ring.segmentize(step_deg).coords:
                            c_val = _LATLNG_TO_CELL(coord[1], coord[0], resolution)
                            cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass
            elif g_type in ("LineString", "LinearRing"):
                try:
                    for coord in g.segmentize(step_deg).coords:
                        c_val = _LATLNG_TO_CELL(coord[1], coord[0], resolution)
                        cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass
            elif g_type == "Point":
                try:
                    c_val = _LATLNG_TO_CELL(g.y, g.x, resolution)
                    cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass

        if not cells and not geom.centroid.is_empty:
            c_pt = geom.centroid
            c_val = _LATLNG_TO_CELL(c_pt.y, c_pt.x, resolution)
            cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
        return sorted(cells)
    except Exception:
        return []


def polyfill_wkb_to_flat_arrow_table(
    arrow_batch: pa.Table,
    target_res: int = 9,
    parent_res: int = 8
) -> pa.Table:
    """[GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-Copy Flat Relational PyArrow Transformer for Isochrones."""
    out_schema = pa.schema([
        pa.field("origin_h3_cell", pa.int64()),
        pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()),
        pa.field("isochrone_h3_cell", pa.int64()),
        pa.field("parent_h3_cell", pa.int64()),
    ])
    if arrow_batch.num_rows == 0:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    orig_col = "origin_h3_cell" if "origin_h3_cell" in arrow_batch.column_names else "origin_h3_res10"
    origins, costings = arrow_batch.column(orig_col).to_pylist(), arrow_batch.column("costing").to_pylist()
    contours, wkbs = arrow_batch.column("contour").to_pylist(), arrow_batch.column("geom_wkb_wgs84").to_pylist()
    f_orig, f_cost, f_cont, f_cell, f_par = [], [], [], [], []
    p_cache: Dict[int, int] = {}

    for i in range(len(origins)):
        if origins[i] is None or wkbs[i] is None:
            continue
        cells = h3_polyfill_udf(wkbs[i], target_res)
        if not cells:
            continue
        o_int, c_str, k_int = int(origins[i]), str(costings[i]), int(contours[i])
        for c in cells:
            f_orig.append(o_int)
            f_cost.append(c_str)
            f_cont.append(k_int)
            f_cell.append(c)
            f_par.append(p_cache.setdefault(c, _h3_int_to_parent(c, parent_res)))

    return pa.Table.from_arrays(
        [pa.array(f_orig, type=pa.int64()), pa.array(f_cost, type=pa.string()), pa.array(f_cont, type=pa.int32()),
         pa.array(f_cell, type=pa.int64()), pa.array(f_par, type=pa.int64())],
        schema=out_schema
    )


def polyfill_divisions_to_flat_arrow_table(
    arrow_batch: pa.Table,
    target_res: int = 9,
    parent_res: int = 8
) -> pa.Table:
    """[GLOBAL-ARC-33], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-UNNEST Flat H3 Bridge Transformer for Divisions."""
    out_schema = pa.schema([
        pa.field("h3_cell", pa.int64()),
        pa.field("parent_h3_cell", pa.int64()),
        pa.field("hierarchy_level", pa.int32()),
        pa.field("division_id", pa.string()),
        pa.field("parent_division_id", pa.string()),
        pa.field("subtype", pa.string()),
        pa.field("name", pa.string()),
        pa.field("name_fr", pa.string()),
        pa.field("name_nl", pa.string()),
    ])
    if arrow_batch.num_rows == 0:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    cols = {k: arrow_batch.column(k).to_pylist() for k in ("division_id", "parent_division_id", "hierarchy_level", "subtype", "name", "name_fr", "name_nl", "geom_wkb_wgs84")}
    f_cell, f_par, f_lvl, f_id, f_pid, f_sub, f_nm, f_fr, f_nl = [], [], [], [], [], [], [], [], []
    p_cache: Dict[int, int] = {}

    for i in range(len(cols["division_id"])):
        if cols["division_id"][i] is None or cols["geom_wkb_wgs84"][i] is None:
            continue
        cells = h3_polyfill_udf(cols["geom_wkb_wgs84"][i], target_res)
        if not cells:
            continue
        lvl_i, d_id = int(cols["hierarchy_level"][i]), str(cols["division_id"][i])
        p_id = str(cols["parent_division_id"][i]) if cols["parent_division_id"][i] is not None else None
        sub_s = str(cols["subtype"][i])
        nm = str(cols["name"][i]) if cols["name"][i] is not None else None
        nm_fr = str(cols["name_fr"][i]) if cols["name_fr"][i] is not None else None
        nm_nl = str(cols["name_nl"][i]) if cols["name_nl"][i] is not None else None
        for c in cells:
            f_cell.append(c)
            f_par.append(p_cache.setdefault(c, _h3_int_to_parent(c, parent_res)))
            f_lvl.append(lvl_i)
            f_id.append(d_id)
            f_pid.append(p_id)
            f_sub.append(sub_s)
            f_nm.append(nm)
            f_fr.append(nm_fr)
            f_nl.append(nm_nl)

    return pa.Table.from_arrays(
        [pa.array(f_cell, type=pa.int64()), pa.array(f_par, type=pa.int64()), pa.array(f_lvl, type=pa.int32()),
         pa.array(f_id, type=pa.string()), pa.array(f_pid, type=pa.string()), pa.array(f_sub, type=pa.string()),
         pa.array(f_nm, type=pa.string()), pa.array(f_fr, type=pa.string()), pa.array(f_nl, type=pa.string())],
        schema=out_schema
    )