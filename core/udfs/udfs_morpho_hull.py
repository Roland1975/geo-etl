# core/udfs/udfs_morpho_hull.py
# VERSION ID: 05

import ast
import json
import logging
from typing import Any, Callable, Dict, List, Optional
import h3
import pyarrow as pa
import shapely
import shapely.geometry
import shapely.wkb

logger = logging.getLogger(__name__)


def _group_flat_cells_to_multipolygon_arrow(arrow_flat: pa.Table) -> pa.Table:
    """[GLOBAL-ARC-32], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Streams flat H3 cells to 1:1 MultiPolygon."""
    out_schema = pa.schema([
        pa.field("origin_h3_cell", pa.int64()), pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()), pa.field("cells_wkb_wgs84", pa.binary()),
    ])
    if arrow_flat.num_rows == 0:
        return pa.Table.from_arrays([pa.array([], type=f.type) for f in out_schema], schema=out_schema)

    orig_col = "origin_h3_cell" if "origin_h3_cell" in arrow_flat.column_names else "origin_h3_res10"
    origins, costings = arrow_flat.column(orig_col).to_pylist(), arrow_flat.column("costing").to_pylist()
    contours, cells = arrow_flat.column("contour").to_pylist(), arrow_flat.column("isochrone_h3_cell").to_pylist()
    out_origins, out_costings, out_contours, out_wkbs = [], [], [], []
    poly_cache: Dict[int, shapely.geometry.Polygon] = {}
    b_fn = h3.cell_to_boundary if hasattr(h3, "cell_to_boundary") else getattr(h3, "h3_to_geo_boundary")

    def _cell_to_poly(c_int: int) -> Optional[shapely.geometry.Polygon]:
        if c_int <= 0:
            return None
        if c_int in poly_cache:
            return poly_cache[c_int]
        try:
            coords = [(pt[1], pt[0]) for pt in b_fn(hex(c_int)[2:])]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            poly_cache[c_int] = shapely.geometry.Polygon(coords)
            return poly_cache[c_int]
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Invalid H3 cell {c_int} in hull boundary: {e}")
            raise RuntimeError(f"[GLOBAL-ARC-27] Invalid H3 cell {c_int} in hull boundary: {e}") from e

    cur_orig: Optional[int] = None
    cur_cost, cur_cont = "", 0
    cur_polys: List[shapely.geometry.Polygon] = []
    for i, (orig, cell) in enumerate(zip(origins, cells)):
        if orig is None or cell is None:
            continue
        orig_int = int(orig)
        if cur_orig is not None and orig_int != cur_orig and cur_polys:
            out_origins.append(cur_orig)
            out_costings.append(cur_cost)
            out_contours.append(cur_cont)
            out_wkbs.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon(cur_polys)))
            cur_polys = []
        cur_orig, cur_cost, cur_cont = orig_int, str(costings[i]), int(contours[i])
        p = _cell_to_poly(int(cell))
        if p is not None:
            cur_polys.append(p)

    if cur_orig is not None and cur_polys:
        out_origins.append(cur_orig)
        out_costings.append(cur_cost)
        out_contours.append(cur_cont)
        out_wkbs.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon(cur_polys)))

    poly_cache.clear()
    return pa.Table.from_arrays(
        [pa.array(out_origins, type=pa.int64()), pa.array(out_costings, type=pa.string()),
         pa.array(out_contours, type=pa.int32()), pa.array(out_wkbs, type=pa.binary())],
        schema=out_schema,
    )

def adaptive_hull_wkb(geom_wkb: Optional[bytes], method: str, ratio: float, tolerance: float) -> Optional[bytes]:
    if geom_wkb is None:
        return None
    try:
        geom = shapely.wkb.loads(geom_wkb)
        if geom.is_empty:
            return None
        if method.lower() == "concave" and hasattr(shapely, "concave_hull"):
            hull = shapely.concave_hull(geom, ratio=ratio)
            if tolerance > 0.0:
                hull = hull.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
        else:
            hull = geom.convex_hull
        return shapely.wkb.dumps(hull)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to compute adaptive hull ({method}): {e}")
        raise RuntimeError(f"[GLOBAL-ARC-27] Failed to compute adaptive hull ({method}): {e}") from e

def build_adaptive_hull_arrow_udf(method: str, ratio: float, tolerance: float) -> Callable[[pa.Array], pa.Array]:
    clean_method = method.lower()

    def adaptive_hull_arrow_udf(wkb_col: pa.Array) -> pa.Array:
        results: List[Optional[bytes]] = []
        for geom_wkb in wkb_col.to_pylist():
            raw = adaptive_hull_wkb(geom_wkb, clean_method, ratio, tolerance)
            if raw is None:
                results.append(None)
                continue
            hull = shapely.wkb.loads(raw)
            results.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon([hull]) if hull.geom_type == "Polygon" else hull))
        return pa.array(results, type=pa.binary())

    return adaptive_hull_arrow_udf

def parse_hull_profile(config: Dict[str, Any], mode: str, contour: int) -> Dict[str, Any]:
    raw, matched_key = next(((v, k) for k, v in config.items() if k.endswith(".isochrone_hull_profiles") or k == "isochrone_hull_profiles"), (None, None))
    if raw is None:
        raise KeyError("[GLOBAL-ARC-25] Configuration key 'isochrone_hull_profiles' is missing.")
    profiles = (json.loads(raw) if raw.strip().startswith("{") else ast.literal_eval(raw)) if isinstance(raw, str) else raw
    if not isinstance(profiles, dict) or mode not in profiles or not isinstance(profiles[mode], dict):
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile for mode '{mode}' in [{matched_key}].")
    profile = profiles[mode].get(contour, profiles[mode].get(str(contour)))
    if not isinstance(profile, dict) or "method" not in profile:
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile for mode '{mode}', contour {contour}m.")
    return profile

def get_hull_sql_expression(config: Dict[str, Any], mode: str, contour: int, geom_cells_col: str = "geom_cells_3812") -> str:
    profile = parse_hull_profile(config, mode, contour)
    method = str(profile["method"]).lower()
    if method == "concave":
        return f"ST_GeomFromWKB(adaptive_hull_wkb(ST_AsWKB({geom_cells_col}), 'concave', {float(profile['ratio'])}, {float(profile['tolerance'])}))"
    if method == "convex":
        return f"ST_ConvexHull({geom_cells_col})"
    raise ValueError(f"[GLOBAL-ARC-25] Unknown hull method '{method}'.")