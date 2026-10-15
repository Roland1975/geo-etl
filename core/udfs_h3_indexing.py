# core/udfs_h3_indexing.py
# VERSION ID: 03

import json
import logging
from typing import List, Optional, Dict, Any, Tuple
import h3
import pyarrow as pa
import shapely.wkb
import shapely.geometry

logger = logging.getLogger(__name__)

_LATLNG_TO_CELL = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
_CELL_TO_LATLNG = h3.cell_to_latlng if hasattr(h3, "cell_to_latlng") else getattr(h3, "h3_to_geo")
_CELL_TO_PARENT = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
_CELL_TO_BOUNDARY = h3.cell_to_boundary if hasattr(h3, "cell_to_boundary") else getattr(h3, "h3_to_geo_boundary")


def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    if h3_int is None:
        return None
    try:
        boundary = _CELL_TO_BOUNDARY(hex(h3_int)[2:])
        coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception as e:
        logger.error(f"UDF Error in H3 WKT boundary generation: {e}")
        return None


def _h3_cell_to_lat_udf(h3_index: Optional[int]) -> float:
    if h3_index is None:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[0])
    except Exception:
        return 0.0


def _h3_cell_to_lng_udf(h3_index: Optional[int]) -> float:
    if h3_index is None:
        return 0.0
    try:
        return float(_CELL_TO_LATLNG(hex(h3_index)[2:])[1])
    except Exception:
        return 0.0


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
    lats, lngs, ress = lat_col.to_pylist(), lng_col.to_pylist(), res_col.to_pylist()
    n = len(lats)
    if n == 0:
        return pa.array([], type=pa.int64())

    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[Optional[int]] = []
    for i in range(n):
        lat, lng = lats[i], lngs[i]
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
        p_str = _CELL_TO_PARENT(hex(h3_index)[2:], parent_res)
        return p_str if isinstance(p_str, int) else int(p_str, 16)
    except Exception:
        return 0


def _h3_to_parent_arrow_udf(h3_col: pa.Array, res_col: pa.Array) -> pa.Array:
    cells, ress = h3_col.to_pylist(), res_col.to_pylist()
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
        key = (int(c), r)
        p_int = cache.get(key)
        if p_int is None:
            p_int = _h3_to_parent_udf(key[0], r)
            cache[key] = p_int
        results.append(p_int)
    return pa.array(results, type=pa.int64())


def _h3_cell_to_res15_centroid_udf(h3_index: Optional[int]) -> Optional[int]:
    if h3_index is None:
        return None
    try:
        lat, lng = _CELL_TO_LATLNG(hex(h3_index)[2:])
        c15 = _LATLNG_TO_CELL(lat, lng, 15)
        return c15 if isinstance(c15, int) else int(c15, 16)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_cell_to_res15_centroid_udf for {h3_index}: {e}")
        raise e


def _h3_cell_to_res15_centroid_arrow_udf(h3_col: pa.Array) -> pa.Array:
    cells = h3_col.to_pylist()
    if not cells:
        return pa.array([], type=pa.int64())
    return pa.array([_h3_cell_to_res15_centroid_udf(c) for c in cells], type=pa.int64())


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


def _h3_polygon_wkb_to_cells_udf(geom_blob: Optional[bytes], res: int) -> List[int]:
    if geom_blob is None:
        return []
    try:
        geom = shapely.wkb.loads(geom_blob)
        if geom.is_empty:
            return []
        step_deg = 0.00005 if res >= 10 else (0.00015 if res == 9 else 0.0005)
        cells: set[int] = set()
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
                        for x in c_list:
                            cells.add(x if isinstance(x, int) else int(x, 16))
                    except Exception:
                        pass
                if hasattr(g, "exterior") and g.exterior:
                    for coord in g.exterior.segmentize(step_deg).coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))
                for ring in getattr(g, "interiors", []):
                    for coord in ring.segmentize(step_deg).coords:
                        h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                        cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))
            elif g_type in ("LineString", "LinearRing"):
                for coord in g.segmentize(step_deg).coords:
                    h_val = _LATLNG_TO_CELL(coord[1], coord[0], res)
                    cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))
            elif g_type == "Point":
                h_val = _LATLNG_TO_CELL(g.y, g.x, res)
                cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))

        if not cells and not geom.centroid.is_empty:
            c_pt = geom.centroid
            h_val = _LATLNG_TO_CELL(c_pt.y, c_pt.x, res)
            cells.add(h_val if isinstance(h_val, int) else int(h_val, 16))
        return list(cells)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in _h3_polygon_wkb_to_cells_udf: {e}")
        raise e


def _h3_polygon_wkb_to_cells_arrow_udf(geom_col: pa.Array, res_col: pa.Array) -> pa.Array:
    wkbs, ress = geom_col.to_pylist(), res_col.to_pylist()
    n = len(wkbs)
    if n == 0:
        return pa.array([], type=pa.list_(pa.int64()))
    single_res = int(ress[0]) if len(ress) == 1 and ress[0] is not None else None
    results: List[List[int]] = []
    for i in range(n):
        wkb_bytes = wkbs[i]
        res_val = single_res if single_res is not None else (int(ress[i]) if ress[i] is not None else None)
        results.append([] if (wkb_bytes is None or res_val is None) else _h3_polygon_wkb_to_cells_udf(wkb_bytes, res_val))
    return pa.array(results, type=pa.list_(pa.int64()))


def _h3_polygon_to_cells_udf(geojson_str: Optional[str], res: int) -> List[int]:
    if not geojson_str:
        return []
    try:
        geom = json.loads(geojson_str)
        polygons = [geom["coordinates"]] if geom.get("type") == "Polygon" else (geom["coordinates"] if geom.get("type") == "MultiPolygon" else [])
        cells: set[int] = set()
        for poly in polygons:
            if not poly:
                continue
            try:
                poly_geojson = {"type": "Polygon", "coordinates": poly}
                c_list = h3.polygon_to_cells(poly_geojson, res) if hasattr(h3, "polygon_to_cells") else h3.polyfill(poly_geojson, res)  # type: ignore
                for x in c_list:
                    cells.add(x if isinstance(x, int) else int(x, 16))
            except Exception:
                pass
            for lng, lat in poly[0]:
                try:
                    c_val = _LATLNG_TO_CELL(lat, lng, res)
                    cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
                except Exception:
                    pass
        return list(cells)
    except Exception:
        return []