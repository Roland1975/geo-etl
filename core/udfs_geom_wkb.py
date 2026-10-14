# core/udfs_geom_wkb.py
# VERSION ID: 01

import logging
import struct
from typing import List, Optional
import pyarrow as pa
import shapely.wkb

logger = logging.getLogger(__name__)

# Fast binary IEEE-754 little-endian WKB 2D Point packer (byteOrder=1, wkbType=1, x, y)
_PACK_WKB_POINT = struct.Struct("<BIdd").pack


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
    """
    [REG-H3-POLY-02], [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for metric line densification.
    """
    wkbs = geom_col.to_pylist()
    steps = step_col.to_pylist()
    n = len(wkbs)
    if n == 0:
        return pa.array([], type=pa.binary())

    single_step = float(steps[0]) if len(steps) == 1 and steps[0] is not None else None
    results: List[Optional[bytes]] = []

    for i in range(n):
        wkb_bytes = wkbs[i]
        step_val = single_step if single_step is not None else (float(steps[i]) if steps[i] is not None else None)
        if wkb_bytes is None or step_val is None:
            results.append(None)
        else:
            results.append(_segmentize_udf(wkb_bytes, step_val))

    return pa.array(results, type=pa.binary())


def _dump_points_udf(geom_blob: Optional[bytes]) -> List[bytes]:
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []

        points_wkb: List[bytes] = []
        geoms = getattr(geom, "geoms", [geom])

        for g in geoms:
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
    """
    [REG-H3-POLY-02], [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for vertex extraction.
    """
    wkbs = geom_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))

    results: List[List[bytes]] = [_dump_points_udf(w) for w in wkbs]
    return pa.array(results, type=pa.list_(pa.binary()))