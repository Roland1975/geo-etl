# core/udfs/udfs_geom_wkb.py
# VERSION ID: 01

import logging
import struct
from typing import Any, List, Optional
import pyarrow as pa
import shapely.geometry
import shapely.wkb

logger = logging.getLogger(__name__)

# Fast binary IEEE-754 little-endian WKB 2D Point packer (byteOrder=1, wkbType=1, x, y)
_PACK_WKB_POINT = struct.Struct("<BIdd").pack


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
            gt = g.geom_type
            if target_strategy in ("polygon", "mixed") and gt == "Polygon":
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon([g])))
            elif target_strategy in ("line", "mixed") and gt in ("LineString", "LinearRing") and g.length > 0.0:
                parts.append(shapely.wkb.dumps(shapely.geometry.MultiLineString([shapely.geometry.LineString(g.coords) if gt == "LinearRing" else g])))
            elif target_strategy in ("point", "mixed") and gt == "Point":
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
        return None if geom.is_empty else shapely.wkb.dumps(geom.segmentize(step))
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _segmentize_udf: {e}")
        raise e


def _segmentize_arrow_udf(geom_col: pa.Array, step_col: pa.Array) -> pa.Array:
    wkbs, steps = geom_col.to_pylist(), step_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.binary())
    single_step = float(steps[0]) if len(steps) == 1 and steps[0] is not None else None
    return pa.array([
        None if (w is None or (single_step is None and steps[i] is None))
        else _segmentize_udf(w, single_step if single_step is not None else float(steps[i]))
        for i, w in enumerate(wkbs)
    ], type=pa.binary())


def _dump_points_udf(geom_blob: Optional[bytes]) -> List[bytes]:
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []
        points_wkb: List[bytes] = []
        for g in _iter_atomic_geoms(geom):
            if g.geom_type in ("LineString", "LinearRing"):
                points_wkb.extend(_PACK_WKB_POINT(1, 1, float(c[0]), float(c[1])) for c in g.coords)
        return points_wkb
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _dump_points_udf: {e}")
        raise e


def _dump_points_arrow_udf(geom_col: pa.Array) -> pa.Array:
    wkbs = geom_col.to_pylist()
    return pa.array([_dump_points_udf(w) for w in wkbs], type=pa.list_(pa.binary())) if wkbs else pa.array([], type=pa.list_(pa.binary()))


def _lateral_offset_points_udf(geom_blob: Optional[bytes], dist: float, step: float) -> List[bytes]:
    if geom_blob is None or dist <= 0.0:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom is None or geom.is_empty:
            return []
        pts: List[bytes] = []
        for g in _iter_atomic_geoms(geom):
            if g.geom_type in ("LineString", "LinearRing") and g.length > 0.0:
                for sd in (dist, -dist):
                    curve = g.offset_curve(sd)
                    if curve is not None and not curve.is_empty:
                        dens = curve.segmentize(step) if step > 0.0 else curve
                        for p in _iter_atomic_geoms(dens):
                            if hasattr(p, "coords"):
                                pts.extend(_PACK_WKB_POINT(1, 1, float(c[0]), float(c[1])) for c in p.coords)
        return pts
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _lateral_offset_points_udf: {e}")
        raise e


def _lateral_offset_points_arrow_udf(geom_col: pa.Array, dist_col: pa.Array, step_col: pa.Array) -> pa.Array:
    wkbs, dists, steps = geom_col.to_pylist(), dist_col.to_pylist(), step_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))
    sd = float(dists[0]) if len(dists) == 1 and dists[0] is not None else None
    ss = float(steps[0]) if len(steps) == 1 and steps[0] is not None else None
    return pa.array([
        [] if (w is None or (sd is None and dists[i] is None) or (ss is None and steps[i] is None))
        else _lateral_offset_points_udf(w, sd if sd is not None else float(dists[i]), ss if ss is not None else float(steps[i]))
        for i, w in enumerate(wkbs)
    ], type=pa.list_(pa.binary()))