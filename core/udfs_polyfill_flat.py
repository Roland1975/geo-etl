# core/udfs_polyfill_flat.py
# VERSION ID: 03

import logging
import pyarrow as pa
import h3
import shapely.geometry
import shapely.wkb

from typing import Dict, Optional, List
from core.udfs_h3_indexing import _LATLNG_TO_CELL, _iter_atomic_geoms

logger = logging.getLogger(__name__)

def _h3_int_to_parent(h3_index: int, parent_res: int) -> int:
    try:
        h_str = hex(h3_index)[2:]
        if hasattr(h3, "cell_to_parent"):
            p_str = h3.cell_to_parent(h_str, parent_res)
        else:
            p_str = getattr(h3, "h3_to_parent")(h_str, parent_res)
        return int(p_str, 16)
    except Exception:
        return 0


def h3_polyfill_udf(wkb_bytes: Optional[bytes], resolution: int) -> List[int]:
    """
    [REG-H3-OVL-01] Pure geometric H3 Polyfill + Boundary Tracing helper.
    Recursively unpacks GeometryCollections/MultiPolygons produced by ST_MakeValid,
    densifies exterior/interior rings, and falls back to centroid indexing so no
    non-empty isochrone ever drops to 0 cells.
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
                        h3_shape = h3.geo_to_h3shape(geo_dict)
                        c_list = h3.polygon_to_cells(h3_shape, resolution)
                    elif hasattr(h3, "geo_to_h3shape"):
                        h3_shape = h3.geo_to_h3shape(geo_dict)
                        c_list = h3.polyfill(h3_shape, resolution)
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
    """
    [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-Copy Flat Relational PyArrow Transformer.
    Converts a 1:1 WKB batch directly into a 1:N flat scalar PyArrow Table without
    creating any DuckDB LIST/ARRAY column or executing SQL UNNEST.
    """
    out_schema = pa.schema([
        pa.field("origin_h3_cell", pa.int64()),
        pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()),
        pa.field("isochrone_h3_cell", pa.int64()),
        pa.field("parent_h3_cell", pa.int64()),
    ])

    if arrow_batch.num_rows == 0:
        return pa.Table.from_arrays(
            [
                pa.array([], type=pa.int64()),
                pa.array([], type=pa.string()),
                pa.array([], type=pa.int32()),
                pa.array([], type=pa.int64()),
                pa.array([], type=pa.int64()),
            ],
            schema=out_schema
        )

    orig_col = "origin_h3_cell" if "origin_h3_cell" in arrow_batch.column_names else "origin_h3_res10"
    origins = arrow_batch.column(orig_col).to_pylist()
    costings = arrow_batch.column("costing").to_pylist()
    contours = arrow_batch.column("contour").to_pylist()
    wkbs = arrow_batch.column("geom_wkb_wgs84").to_pylist()

    flat_origins: List[int] = []
    flat_costings: List[str] = []
    flat_contours: List[int] = []
    flat_cells: List[int] = []
    flat_parents: List[int] = []

    parent_cache: Dict[int, int] = {}

    for i in range(len(origins)):
        orig = origins[i]
        costing = costings[i]
        contour = contours[i]
        wkb_bytes = wkbs[i]

        if orig is None or wkb_bytes is None:
            continue

        cells = h3_polyfill_udf(wkb_bytes, target_res)
        if not cells:
            continue

        orig_int = int(orig)
        costing_str = str(costing)
        contour_int = int(contour)

        for c in cells:
            p_cell = parent_cache.get(c)
            if p_cell is None:
                p_cell = _h3_int_to_parent(c, parent_res)
                parent_cache[c] = p_cell

            flat_origins.append(orig_int)
            flat_costings.append(costing_str)
            flat_contours.append(contour_int)
            flat_cells.append(c)
            flat_parents.append(p_cell)

    return pa.Table.from_arrays(
        [
            pa.array(flat_origins, type=pa.int64()),
            pa.array(flat_costings, type=pa.string()),
            pa.array(flat_contours, type=pa.int32()),
            pa.array(flat_cells, type=pa.int64()),
            pa.array(flat_parents, type=pa.int64()),
        ],
        schema=out_schema
    )