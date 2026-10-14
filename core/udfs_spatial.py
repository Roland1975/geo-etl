# core/udfs_spatial.py
# VERSION ID: 20
import ast
import json
import logging
import struct
import duckdb
import h3
import pyarrow as pa
import shapely
import shapely.wkb
import shapely.geometry
from typing import List, Optional, Dict, Any, Tuple

logger = logging.getLogger(__name__)

# Fast binary IEEE-754 little-endian WKB 2D Point packer (byteOrder=1, wkbType=1, x, y)
_PACK_WKB_POINT = struct.Struct("<BIdd").pack
_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
_CELL_TO_LATLNG = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")
_CELL_TO_PARENT = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")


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
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for metric line densification.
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
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for vertex extraction.
    """
    wkbs = geom_col.to_pylist()
    if not wkbs:
        return pa.array([], type=pa.list_(pa.binary()))

    results: List[List[bytes]] = [_dump_points_udf(w) for w in wkbs]
    return pa.array(results, type=pa.list_(pa.binary()))


def _h3_latlng_to_cell_udf(lat: Optional[float], lng: Optional[float], res: int) -> Optional[int]:
    if lat is None or lng is None:
        return None
    try:
        h_val = _LATLNG_TO_CELL(lat, lng, res)
        return h_val if isinstance(h_val, int) else int(h_val, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_latlng_to_cell_udf for lat {lat}, lng {lng}: {e}")
        raise e


def _h3_latlng_to_cell_arrow_udf(lat_col: pa.Array, lng_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 point indexing.
    """
    lats = lat_col.to_pylist()
    lngs = lng_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(lats)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[Optional[int]] = []

    for i in range(n):
        lat = lats[i]
        lng = lngs[i]
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if lat is None or lng is None or res_val is None:
            results.append(None)
            continue
        try:
            h_val = _LATLNG_TO_CELL(lat, lng, res_val)
            results.append(h_val if isinstance(h_val, int) else int(h_val, 16))
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Error in _h3_latlng_to_cell_udf for lat {lat}, lng {lng}: {e}")
            raise e

    return pa.array(results, type=pa.int64())


def _h3_to_parent_udf(h3_index: Optional[int], parent_res: int) -> int:
    if h3_index is None:
        return 0
    try:
        h_str = hex(h3_index)[2:]
        p_str = _CELL_TO_PARENT(h_str, parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception:
        return 0


def _h3_to_parent_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 parent resolution with batch memoization.
    """
    cells = h3_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(cells)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    cache: Dict[Tuple[int, int], int] = {}
    results: List[int] = []

    for i in range(n):
        c = cells[i]
        r = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if c is None or r is None:
            results.append(0)
            continue
        c_int = int(c)
        key = (c_int, r)
        p_int = cache.get(key)
        if p_int is None:
            try:
                h_str = hex(c_int)[2:]
                p_str = _CELL_TO_PARENT(h_str, r)
                p_int = p_str if isinstance(p_str, int) else int(p_str, 16)
            except Exception:
                p_int = 0
            cache[key] = p_int
        results.append(p_int)

    return pa.array(results, type=pa.int64())


def _h3_cell_to_res15_centroid_udf(h3_index: Optional[int]) -> Optional[int]:
    """
    [REG-VAL-04] & [REG-VAL-08] Direct mathematical H3 center to Res 15 cell conversion without WKT/GEOS overhead.
    """
    if h3_index is None:
        return None
    try:
        h_str = hex(h3_index)[2:]
        lat, lng = _CELL_TO_LATLNG(h_str)
        c15 = _LATLNG_TO_CELL(lat, lng, 15)
        return c15 if isinstance(c15, int) else int(c15, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cell_to_res15_centroid_udf for {h3_index}: {e}")
        raise e


def _h3_cell_to_res15_centroid_arrow_udf(h3_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for H3 Res 15 mathematical centroid resolution.
    """
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.int64())

    results: List[Optional[int]] = [_h3_cell_to_res15_centroid_udf(c) for c in cells]
    return pa.array(results, type=pa.int64())


def _iter_atomic_geoms(geom: Any) -> List[Any]:
    """
    Recursively flattens Multi* and GeometryCollection objects into atomic geometries.
    """
    stack = [geom]
    atomic: List[Any] = []
    while stack:
        curr = stack.pop()
        if curr is None or curr.is_empty:
            continue
        if hasattr(curr, "geoms"):
            stack.extend(curr.geoms)
        else:
            atomic.append(curr)
    return atomic


def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
    """
    [REG-GEO-04] & [REG-H3-OVL-01] Unified Binary WKB Exhaustive H3 Extractor
    (Interior Polyfill + Densified Ring/Line Vertex Tracing + Point Indexing + Centroid Fallback).
    Handles Polygons, MultiPolygons, LineStrings, MultiLineStrings, Points, MultiPoints,
    and GeometryCollections (e.g. base_water mixed topologies) directly in the Entity Store.
    """
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []

        step_deg = 0.00005 if res >= 10 else (0.00015 if res == 9 else 0.0005)
        cells: set[int] = set()
        atomic_geoms = _iter_atomic_geoms(geom)

        for g in atomic_geoms:
            g_type = g.geom_type

            if g_type == "Polygon":
                # 1. Native Interior Polyfill (tolerates small polygons down to 1e-12 deg^2 ~ 0.008 m^2)
                if g.area >= 1e-12:
                    try:
                        geo_dict = shapely.geometry.mapping(g)
                        if hasattr(h3, "polygon_to_cells"):
                            c_list = h3.polygon_to_cells(h3.geo_to_h3shape(geo_dict), res)
                        else:
                            c_list = h3.polyfill(geo_dict, res, geo_json_conformant=True)  # type: ignore
                        for x in c_list:
                            cells.add(x if isinstance(x, int) else int(x, 16))
                    except Exception:
                        pass

                # 2. Densified Exhaustive Boundary Ring Tracing [REG-GEO-04]
                if hasattr(g, "exterior") and g.exterior:
                    dense_ext = g.exterior.segmentize(step_deg)
                    for coord in dense_ext.coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

                for ring in getattr(g, "interiors", []):
                    dense_ring = ring.segmentize(step_deg)
                    for coord in dense_ring.coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

            elif g_type in ("LineString", "LinearRing"):
                # [REG-GEO-04] Densified Line Tracing for mixed topologies (e.g. base_water canals & rivers)
                dense_line = g.segmentize(step_deg)
                for coord in dense_line.coords:
                    h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                    cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

            elif g_type == "Point":
                h_val = _LATLNG_TO_CELL(g.y, g.x, res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        # 3. Centroid Fallback for degenerate slivers
        if not cells:
            c_pt = geom.centroid
            if not c_pt.is_empty:
                h_val = _LATLNG_TO_CELL(c_pt.y, c_pt.x, res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        return list(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
        raise e


def _h3_polygon_wkb_to_cells_arrow_udf(geom_col: pa.Array, res_col: pa.Array) -> pa.Array:
    """
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for exhaustive WKB polygon/mixed H3 indexing.
    """
    wkbs = geom_col.to_pylist()
    ress = res_col.to_pylist()
    n = len(wkbs)
    if n == 0:
        return pa.array([], type=pa.list_(pa.int64()))

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[List[int]] = []

    for i in range(n):
        wkb_bytes = wkbs[i]
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        if wkb_bytes is None or res_val is None:
            results.append([])
        else:
            results.append(_h3_polygon_wkb_to_cells_udf(wkb_bytes, res_val))

    return pa.array(results, type=pa.list_(pa.int64()))


def _h3_cells_to_multipolygon_wkb_udf(cells: List[int]) -> Optional[bytes]:
    """
    [GLOBAL-ARC-32] Reconstitute metric footprint of H3 cells as strict WGS84 MultiPolygon.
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


def _h3_polygon_to_cells_udf(geojson_str: Optional[str], res: int) -> List[int]:
    """
    [REG-GEO-04] Legacy GeoJSON H3 extractor retained for backward compatibility.
    """
    if not geojson_str:
        return []
    try:
        geom = json.loads(geojson_str)
        polygons = []
        if geom.get("type") == "Polygon":
            polygons = [geom["coordinates"]]
        elif geom.get("type") == "MultiPolygon":
            polygons = geom["coordinates"]
        else:
            return []

        cells: set[int] = set()
        for poly in polygons:
            if not poly:
                continue

            poly_geojson = {"type": "Polygon", "coordinates": poly}
            try:
                if hasattr(h3, "polygon_to_cells"):
                    c_list = h3.polygon_to_cells(poly_geojson, res)
                else:
                    c_list = h3.polyfill(poly_geojson, res)  # type: ignore

                for x in c_list:
                    cells.add(x if isinstance(x, int) else int(x, 16))
            except Exception:
                pass

            exterior_ring = poly[0]
            for lng, lat in exterior_ring:
                try:
                    c_val = _LATLNG_TO_CELL(lat, lng, res)
                    cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass

        return list(cells)
    except Exception:
        return []


def register_core_spatial_udfs(conn: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Registers vectorized PyArrow UDFs for high-throughput spatial indexing.
    """
    def _safe_register(name: str, func: Any, params: list, ret_type: Any, **kwargs: Any) -> None:
        try:
            conn.create_function(name, func, params, ret_type, **kwargs)
        except duckdb.NotImplementedException:
            pass

    _safe_register("ST_Segmentize_UDF", _segmentize_arrow_udf, [bytes, float], bytes, type="arrow", null_handling="special")
    _safe_register("ST_DumpPoints_UDF", _dump_points_arrow_udf, [bytes], "BLOB[]", type="arrow", null_handling="special")
    _safe_register("h3_latlng_to_cell_udf", _h3_latlng_to_cell_arrow_udf, [float, float, int], int, type="arrow", null_handling="special")
    _safe_register("h3_to_parent_udf", _h3_to_parent_arrow_udf, [int, int], int, type="arrow", null_handling="special")
    _safe_register("h3_cell_to_res15_centroid_udf", _h3_cell_to_res15_centroid_arrow_udf, [int], int, type="arrow", null_handling="special")
    _safe_register("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_arrow_udf, [bytes, int], "BIGINT[]", type="arrow", null_handling="special")
    _safe_register("h3_cells_to_multipolygon_wkb_udf", _h3_cells_to_multipolygon_wkb_udf, ["BIGINT[]"], bytes, null_handling="special")
    _safe_register("h3_polygon_to_cells_udf", _h3_polygon_to_cells_udf, ["VARCHAR", "INTEGER"], "BIGINT[]", null_handling="special")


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