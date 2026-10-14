# core/udfs_morpho_hull.py
# VERSION ID: 01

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
    """
    [GLOBAL-ARC-32] Reconstitutes metric footprint of H3 cells as strict WGS84 MultiPolygon.
    """
    if not cells:
        return None
    try:
        polys = []
        for c in cells:
            h_str = hex(c)[2:]
            if hasattr(h3, "cell_to_boundary"):
                boundary = h3.cell_to_boundary(h_str)
            else:
                boundary = h3.h3_to_geo_boundary(h_str)  # type: ignore

            coords = [(pt[1], pt[0]) for pt in boundary]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            polys.append(shapely.geometry.Polygon(coords))

        if not polys:
            return None
        return shapely.wkb.dumps(shapely.geometry.MultiPolygon(polys))
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cells_to_multipolygon_wkb_udf: {e}")
        raise e


def adaptive_hull_wkb(
    geom_wkb: Optional[bytes],
    method: str,
    ratio: float,
    tolerance: float
) -> Optional[bytes]:
    """
    [REG-VAL-06] Computes the adaptive morphological hull (Convex or Concave + Smoothing)
    in metric Belgian Lambert 2008 (EPSG:3812).
    [GLOBAL-ARC-25] Zero permissive default values. All parameters must be explicitly provided.
    """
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


def build_adaptive_hull_arrow_udf(
    method: str,
    ratio: float,
    tolerance: float
) -> Callable[[pa.Array], pa.Array]:
    """
    [GLOBAL-ARC-49] & [REG-VAL-06] Vectorized PyArrow UDF (type='arrow') for morphological hull computation.
    Processes metric EPSG:3812 WKB geometries in C++/Shapely and returns a flat binary WKB vector.
    """
    clean_method = method.lower()

    def adaptive_hull_arrow_udf(wkb_col: pa.Array) -> pa.Array:
        wkbs = wkb_col.to_pylist()
        results: List[Optional[bytes]] = []

        for geom_wkb in wkbs:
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
    """
    [REG-VAL-06] Extracts the parametric hull configuration for a given transport mode and contour.
    [DAG-ARCHITECTURE] Scans the config dictionary globally for any key ending with '.isochrone_hull_profiles'
    to ensure it resolves properly regardless of the active alias name.
    [GLOBAL-ARC-25] Strict fail-fast evaluation.
    """
    raw = None
    matched_key = None

    for k, v in config.items():
        if k.endswith(".isochrone_hull_profiles") or k == "isochrone_hull_profiles":
            raw = v
            matched_key = k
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