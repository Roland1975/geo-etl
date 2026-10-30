# core/udfs/udfs_polygon_h3.py
# VERSION ID: 03

import logging
from typing import Any, List, Optional
import h3
import pyarrow as pa
import shapely.geometry
import shapely.wkb

from core.udfs.udfs_geom_wkb import _iter_atomic_geoms

logger = logging.getLogger(__name__)

_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")


def _polyfill_valid_polygon(g: shapely.geometry.Polygon, res: int) -> List[int]:
    """
    [REG-H3-OVL-01] & [GLOBAL-ARC-27] Resilient H3 interior polyfill on valid polygons.
    Sliver polygons that trigger C-level H3 ValueError/RuntimeError fall back cleanly to boundary tracing.
    """
    if not g.is_valid or g.area < 1e-12 or len(g.exterior.coords) < 4:
        return []
    gd = shapely.geometry.mapping(g)
    try:
        if hasattr(h3, "polygon_to_cells"):
            cl = h3.polygon_to_cells(h3.geo_to_h3shape(gd), res)
        else:
            cl = h3.polyfill(gd, res, geo_json_conformant=True)  # type: ignore
    except (ValueError, RuntimeError) as e:
        logger.debug(f"[REG-H3-OVL-01] Degenerate sliver polygon skipped by H3 interior polyfill: {e}")
        return []
    return [x if isinstance(x, int) else int(x, 16) for x in cl]


def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
    """
    [REG-GEO-04] & [GLOBAL-ARC-20] Exhaustive H3 polyfill + boundary/line vertex tracing on WKB.
    """
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []
        step_deg = 0.00005 if res >= 10 else (0.00015 if res == 9 else 0.0005)
        cells: set[int] = set()

        def _add(coords: Any) -> None:
            for c in coords:
                hv = _LATLNG_TO_CELL(c[1], c[0], res)
                cells.add(hv if isinstance(hv, int) else int(hv, 16))

        for g in _iter_atomic_geoms(geom):
            gt = g.geom_type
            if gt == "Polygon":
                cells.update(_polyfill_valid_polygon(g, res))
                if getattr(g, "exterior", None):
                    _add(g.exterior.segmentize(step_deg).coords)
                for ring in getattr(g, "interiors", []):
                    _add(ring.segmentize(step_deg).coords)
            elif gt in ("LineString", "LinearRing"):
                _add(g.segmentize(step_deg).coords)
            elif gt == "Point":
                _add([(g.x, g.y)])
        if not cells and not geom.centroid.is_empty:
            _add([(geom.centroid.x, geom.centroid.y)])
        return list(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
        raise e


def _h3_polygon_wkb_to_cells_arrow_udf(geom_col: pa.Array, res_col: pa.Array) -> pa.Array:
    wkbs, ress = geom_col.to_pylist(), res_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.int64()))
    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[List[int]] = []
    for i, wkb_bytes in enumerate(wkbs):
        res_val = single_res if single_res is not None else (
            int(ress[i]) if ress[i] is not None else None
        )
        if wkb_bytes is None or res_val is None:
            results.append([])
        else:
            results.append(_h3_polygon_wkb_to_cells_udf(wkb_bytes, res_val))
    return pa.array(results, type=pa.list_(pa.int64()))