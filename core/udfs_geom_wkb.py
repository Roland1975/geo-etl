# core/udfs_geom_wkb.py
# VERSION ID: 03

import logging
import struct
from typing import Any, List, Optional
import h3
import pyarrow as pa
import shapely.geometry
import shapely.wkb

logger = logging.getLogger(__name__)

# Fast binary IEEE-754 little-endian WKB 2D Point packer (byteOrder=1, wkbType=1, x, y)
_PACK_WKB_POINT = struct.Struct("<BIdd").pack
_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")


def _iter_atomic_geoms(geom: Any) -> List[Any]:
    stack, atomic = [geom], []
    while stack:
        curr = stack.pop()
        if curr is None or curr.is_empty:
            continue
        if hasattr(curr, "geoms"):
            stack.extend(curr.geoms)
        else:
            atomic.append(curr)
    return atomic


def _extract_multipart_wkb_list(wkb_bytes: Optional[bytes], target_strategy: str) -> List[bytes]:
    """
    [GLOBAL-ARC-10] & [GLOBAL-ARC-22] Unpacks a WKB geometry (from ST_Intersection)
    into a list of strictly typed atomic Multi* WKB geometries matching the target topological dimension.
    """
    if wkb_bytes is None:
        return []
    try:
        geom = shapely.wkb.loads(wkb_bytes)
        if geom is None or geom.is_empty:
            return []
        parts: List[bytes] = []
        for g in _iter_atomic_geoms(geom):
            if g.is_empty:
                continue
            g_type = g.geom_type
            if target_strategy in ("polygon", "mixed") and g_type == "Polygon":
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon([g])))
            elif target_strategy in ("line", "mixed") and g_type in ("LineString", "LinearRing") and g.length > 0.0:
                line = shapely.geometry.LineString(g.coords) if g_type == "LinearRing" else g
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiLineString([line])))
            elif target_strategy in ("point", "mixed") and g_type == "Point":
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiPoint([g])))
        return parts
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _extract_multipart_wkb_list: {e}")
        raise e


def _extract_multipart_arrow_udf(wkb_col: pa.Array, strategy_col: pa.Array) -> pa.Array:
    wkbs, strategies = wkb_col.to_pylist(), strategy_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))
    single_strat = str(strategies[0]) if len(strategies) == 1 and strategies[0] is not None else None
    results = [
        _extract_multipart_wkb_list(wkbs[i], single_strat if single_strat is not None else str(strategies[i] or "mixed"))
        for i in range(len(wkbs))
    ]
    return pa.array(results, type=pa.list_(pa.binary()))


def _segmentize_udf(geom_blob: Optional[bytes], step: float) -> Optional[bytes]:
    if geom_blob is None:
        return None
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return None
        return shapely.wkb.dumps(geom.segmentize(step))
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _segmentize_udf: {e}")
        raise e


def _segmentize_arrow_udf(geom_col: pa.Array, step_col: pa.Array) -> pa.Array:
    wkbs, steps = geom_col.to_pylist(), step_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.binary())
    single_step = float(steps[0]) if len(steps) == 1 and steps[0] is not None else None
    results: List[Optional[bytes]] = []
    for i, wkb_bytes in enumerate(wkbs):
        step_val = single_step if single_step is not None else (float(steps[i]) if steps[i] is not None else None)
        results.append(None if (wkb_bytes is None or step_val is None) else _segmentize_udf(wkb_bytes, step_val))
    return pa.array(results, type=pa.binary())


def _dump_points_udf(geom_blob: Optional[bytes]) -> List[bytes]:
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []
        points_wkb: List[bytes] = []
        for g in getattr(geom, "geoms", [geom]):
            g_type = g.geom_type
            if g_type in ("LineString", "LinearRing"):
                for c in g.coords:
                    points_wkb.append(_PACK_WKB_POINT(1, 1, float(c[0]), float(c[1])))
            elif g_type == "MultiLineString":
                for line in getattr(g, "geoms", []):
                    for c in line.coords:
                        points_wkb.append(_PACK_WKB_POINT(1, 1, float(c[0]), float(c[1])))
        return points_wkb
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _dump_points_udf: {e}")
        raise e


def _dump_points_arrow_udf(geom_col: pa.Array) -> pa.Array:
    wkbs = geom_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))
    return pa.array([_dump_points_udf(w) for w in wkbs], type=pa.list_(pa.binary()))


def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
    """
    [REG-GEO-04] Exhaustive binary WKB H3 indexer (Polygons, Lines, Points & Mixed Topologies).
    """
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []
        step_deg = 0.00005 if res >= 10 else (0.00015 if res == 9 else 0.0005)
        cells: set[int] = set()

        def _add_coords(coords: Any) -> None:
            for c in coords:
                h_val = _LATLNG_TO_CELL(c[1], c[0], res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        for g in _iter_atomic_geoms(geom):
            g_type = g.geom_type
            if g_type == "Polygon":
                if g.area >= 1e-12:
                    try:
                        geo_dict = shapely.geometry.mapping(g)
                        c_list = (
                            h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                            if hasattr(h3, "polygon_to_cells")
                            else h3.polyfill(geo_dict, res, geo_json_conformant=True)  # type: ignore
                        )
                        cells.update(x if isinstance(x, int) else int(x, 16) for x in c_list)
                    except Exception:
                        pass
                if getattr(g, "exterior", None):
                    _add_coords(g.exterior.segmentize(step_deg).coords)
                for ring in getattr(g, "interiors", []):
                    _add_coords(ring.segmentize(step_deg).coords)
            elif g_type in ("LineString", "LinearRing"):
                _add_coords(g.segmentize(step_deg).coords)
            elif g_type == "Point":
                _add_coords([(g.x, g.y)])

        if not cells and not geom.centroid.is_empty:
            _add_coords([(geom.centroid.x, geom.centroid.y)])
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
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        results.append([] if (wkb_bytes is None or res_val is None) else _h3_polygon_wkb_to_cells_udf(wkb_bytes, res_val))
    return pa.array(results, type=pa.list_(pa.int64()))