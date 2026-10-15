# core/udfs_morpho_hull.py
# VERSION ID: 03

import ast
import json
import logging
from typing import Callable, List, Optional, Dict, Any
import h3
import pyarrow as pa
import shapely
import shapely.wkb
import shapely.geometry

logger = logging.getLogger(__name__)


def _h3_cells_to_multipolygon_wkb_udf(cells: List[int]) -> Optional[bytes]:
    if not cells:
        return None
    try:
        polys = []
        for c in cells:
            h_str = hex(c)[2:]
            boundary = h3.cell_to_boundary(h_str) if hasattr(h3, "cell_to_boundary") else h3.h3_to_geo_boundary(h_str)  # type: ignore
            coords = [(pt[1], pt[0]) for pt in boundary]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            polys.append(shapely.geometry.Polygon(coords))
        return shapely.wkb.dumps(shapely.geometry.MultiPolygon(polys)) if polys else None
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cells_to_multipolygon_wkb_udf: {e}")
        raise e


def _group_flat_cells_to_multipolygon_arrow(arrow_flat: pa.Table) -> pa.Table:
    """
    [GLOBAL-ARC-32], [GLOBAL-ARC-45] & [GLOBAL-ARC-49]
    Streams a sorted flat H3 table and constructs a 1:1 PyArrow Table containing the WGS84 MultiPolygon WKB per origin.
    """
    out_schema = pa.schema([
        pa.field("origin_h3_cell", pa.int64()),
        pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()),
        pa.field("cells_wkb_wgs84", pa.binary()),
    ])
    if arrow_flat.num_rows == 0:
        return pa.Table.from_arrays(
            [pa.array([], type=pa.int64()), pa.array([], type=pa.string()), pa.array([], type=pa.int32()), pa.array([], type=pa.binary())],
            schema=out_schema
        )

    orig_col = "origin_h3_cell" if "origin_h3_cell" in arrow_flat.column_names else "origin_h3_res10"
    origins = arrow_flat.column(orig_col).to_pylist()
    costings = arrow_flat.column("costing").to_pylist()
    contours = arrow_flat.column("contour").to_pylist()
    cells = arrow_flat.column("isochrone_h3_cell").to_pylist()

    out_origins: List[int] = []
    out_costings: List[str] = []
    out_contours: List[int] = []
    out_wkbs: List[Optional[bytes]] = []
    poly_cache: Dict[int, shapely.geometry.Polygon] = {}

    def _cell_to_poly(c_int: int) -> Optional[shapely.geometry.Polygon]:
        cached = poly_cache.get(c_int)
        if cached is not None:
            return cached
        try:
            h_str = hex(c_int)[2:]
            boundary = h3.cell_to_boundary(h_str) if hasattr(h3, "cell_to_boundary") else getattr(h3, "h3_to_geo_boundary")(h_str)
            coords = [(pt[1], pt[0]) for pt in boundary]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            poly = shapely.geometry.Polygon(coords)
            poly_cache[c_int] = poly
            return poly
        except Exception:
            return None

    current_orig: Optional[int] = None
    current_costing = ""
    current_contour = 0
    current_polys: List[shapely.geometry.Polygon] = []

    for i in range(len(origins)):
        orig, cell = origins[i], cells[i]
        if orig is None or cell is None:
            continue
        orig_int = int(orig)
        if current_orig is not None and orig_int != current_orig:
            if current_polys:
                out_origins.append(current_orig)
                out_costings.append(current_costing)
                out_contours.append(current_contour)
                out_wkbs.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon(current_polys)))
            current_polys = []
        current_orig = orig_int
        current_costing = str(costings[i])
        current_contour = int(contours[i])
        p = _cell_to_poly(int(cell))
        if p is not None:
            current_polys.append(p)

    if current_orig is not None and current_polys:
        out_origins.append(current_orig)
        out_costings.append(current_costing)
        out_contours.append(current_contour)
        out_wkbs.append(shapely.wkb.dumps(shapely.geometry.MultiPolygon(current_polys)))

    poly_cache.clear()
    return pa.Table.from_arrays(
        [pa.array(out_origins, type=pa.int64()), pa.array(out_costings, type=pa.string()), pa.array(out_contours, type=pa.int32()), pa.array(out_wkbs, type=pa.binary())],
        schema=out_schema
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
        logger.warning(f"Failed to calculate adaptive hull: {e}")
        return None


def build_adaptive_hull_arrow_udf(method: str, ratio: float, tolerance: float) -> Callable[[pa.Array], pa.Array]:
    clean_method = method.lower()

    def adaptive_hull_arrow_udf(wkb_col: pa.Array) -> pa.Array:
        results: List[Optional[bytes]] = []
        for geom_wkb in wkb_col.to_pylist():
            if geom_wkb is None:
                results.append(None)
                continue
            try:
                geom = shapely.wkb.loads(geom_wkb)
                if geom.is_empty:
                    results.append(None)
                    continue
                if clean_method == "concave" and hasattr(shapely, "concave_hull"):
                    hull = shapely.concave_hull(geom, ratio=ratio)
                    if tolerance > 0.0:
                        hull = hull.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
                else:
                    hull = geom.convex_hull
                if hull.geom_type == "Polygon":
                    hull = shapely.geometry.MultiPolygon([hull])
                results.append(shapely.wkb.dumps(hull))
            except Exception:
                results.append(None)
        return pa.array(results, type=pa.binary())

    return adaptive_hull_arrow_udf


def parse_hull_profile(config: Dict[str, Any], mode: str, contour: int) -> Dict[str, Any]:
    raw, matched_key = None, None
    for k, v in config.items():
        if k.endswith(".isochrone_hull_profiles") or k == "isochrone_hull_profiles":
            raw, matched_key = v, k
            break
    if raw is None:
        raise KeyError("[GLOBAL-ARC-25] Configuration key 'isochrone_hull_profiles' is missing from INI across all alias namespaces.")
    if isinstance(raw, str):
        try:
            profiles = json.loads(raw)
        except Exception:
            profiles = ast.literal_eval(raw)
    elif isinstance(raw, dict):
        profiles = raw
    else:
        raise TypeError(f"[GLOBAL-ARC-25] '{matched_key}' must be a dict or valid JSON/dict string, got {type(raw)}.")
    if mode not in profiles:
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile definition for mode '{mode}' in INI [{matched_key}].")
    mode_contours = profiles[mode]
    if not isinstance(mode_contours, dict):
        raise TypeError(f"[GLOBAL-ARC-25] Hull contours for mode '{mode}' must be a dictionary of contours.")
    if contour in mode_contours:
        profile = mode_contours[contour]
    elif str(contour) in mode_contours:
        profile = mode_contours[str(contour)]
    else:
        raise KeyError(f"[GLOBAL-ARC-25] Missing hull profile definition for mode '{mode}' and contour {contour}m in INI [{matched_key}].")
    if not isinstance(profile, dict) or "method" not in profile:
        raise KeyError(f"[GLOBAL-ARC-25] Hull profile for mode '{mode}' and contour {contour}m must explicitly specify a 'method' ('convex' or 'concave').")
    return profile


def get_hull_sql_expression(config: Dict[str, Any], mode: str, contour: int, geom_cells_col: str = "geom_cells_3812") -> str:
    profile = parse_hull_profile(config, mode, contour)
    method = str(profile["method"]).lower()
    if method == "concave":
        return f"ST_GeomFromWKB(adaptive_hull_wkb(ST_AsWKB({geom_cells_col}), 'concave', {float(profile['ratio'])}, {float(profile['tolerance'])}))"
    if method == "convex":
        return f"ST_ConvexHull({geom_cells_col})"
    raise ValueError(f"[GLOBAL-ARC-25] Unknown hull method '{method}'.")