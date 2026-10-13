# core/udfs_matrix.py
# VERSION ID: 13
import json
import logging
from typing import Callable, Any, Dict, Optional, List
import pyarrow as pa
import h3
import shapely
import shapely.geometry
import shapely.wkb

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
    Tolerates degenerate geometries by returning an empty list instead of crashing.
    """
    if wkb_bytes is None:
        return []
    try:
        geom = shapely.wkb.loads(wkb_bytes)
        if geom.geom_type in ["LineString", "MultiLineString"]:
            geom = geom.buffer(0.0001)
        if geom.geom_type not in ["Polygon", "MultiPolygon"]:
            return []

        cells: set[int] = set()
        geoms_to_process = getattr(geom, "geoms", [geom])

        for g in geoms_to_process:
            if g.geom_type not in ("Polygon", "MultiPolygon"):
                continue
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
                    for lng, lat in g.exterior.coords:
                        if hasattr(h3, "latlng_to_cell"):
                            c_val = h3.latlng_to_cell(lat, lng, resolution)
                        else:
                            c_val = h3.geo_to_h3(lat, lng, resolution)  # type: ignore
                        cells.add(c_val if isinstance(c_val, int) else int(c_val, 16))
            except Exception:
                pass

        return sorted(cells)
    except Exception:
        return []


def polyfill_wkb_to_flat_arrow_table(
    arrow_batch: pa.Table,
    target_res: int = 10,
    parent_res: int = 9
) -> pa.Table:
    """
    [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Zero-Copy Flat Relational PyArrow Transformer.
    Converts a 1:1 WKB batch directly into a 1:N flat scalar PyArrow Table without
    creating any DuckDB LIST/ARRAY column or executing SQL UNNEST.
    """
    out_schema = pa.schema([
        pa.field("origin_h3_res10", pa.int64()),
        pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()),
        pa.field("isochrone_h3_cell", pa.int64()),
        pa.field("parent_h3_res9", pa.int64()),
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

    origins = arrow_batch.column("origin_h3_res10").to_pylist()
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


def build_valhalla_isochrone_udf(
    api_url: str,
    smoothing_profiles: Dict[str, Any],
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    timeout_sec: int = 30
) -> Callable[[pa.Array, pa.Array, pa.Array, pa.Array, pa.Array], pa.Array]:
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for Valhalla HTTP Calls.
    [GLOBAL-ARC-23] Anti-OOM: Converts GeoJSON to binary WKB immediately and returns pa.binary().
    [GLOBAL-ARC-39] Zero-Nested Threading: 1 synchronous HTTP session per worker.
    """
    import requests
    from requests.adapters import HTTPAdapter

    def valhalla_isochrone_wkb_udf(
        lon_col: pa.Array,
        lat_col: pa.Array,
        costing_col: pa.Array,
        contour_col: pa.Array,
        opts_col: pa.Array
    ) -> pa.Array:
        lons = lon_col.to_pylist()
        lats = lat_col.to_pylist()
        costings = costing_col.to_pylist()
        contours = contour_col.to_pylist()
        opts = opts_col.to_pylist()

        results: List[Optional[bytes]] = []

        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        for i in range(len(lons)):
            lon = lons[i]
            lat = lats[i]
            costing = costings[i]
            contour = contours[i]
            opt_str = opts[i]

            if lon is None or lat is None or costing is None or contour is None:
                results.append(None)
                continue

            custom_opts = {}
            if opt_str:
                try:
                    custom_opts = json.loads(opt_str)
                except Exception:
                    pass

            req_payload: Dict[str, Any] = {
                "locations": [{"lat": lat, "lon": lon}],
                "costing": costing,
                "contours": [{"time": contour}],
                "polygons": True
            }

            if costing in smoothing_profiles and contour in smoothing_profiles[costing]:
                profile = smoothing_profiles[costing][contour]
                req_payload["denoise"] = float(profile.get("denoise", 1.0))
                req_payload["generalize"] = float(profile.get("generalize", 0.0))

            if custom_opts:
                if "costing_options" not in req_payload:
                    req_payload["costing_options"] = {costing: {}}
                elif costing not in req_payload["costing_options"]:
                    req_payload["costing_options"][costing] = {}

                for k, v in custom_opts.items():
                    req_payload["costing_options"][costing][k] = v

            try:
                response = session.post(f"{api_url}/isochrone", json=req_payload, timeout=timeout_sec)
                response.raise_for_status()
                data = response.json()
                features = data.get("features", [])
                if features:
                    geom_shape = shapely.geometry.shape(features[0]["geometry"])
                    results.append(shapely.wkb.dumps(geom_shape))
                else:
                    results.append(None)
            except Exception:
                results.append(None)

        if len(lons) > 0 and progress_callback is not None:
            progress_callback(costings[0] if costings else "unknown", contours[0] if contours else 0, len(lons))

        session.close()
        return pa.array(results, type=pa.binary())

    return valhalla_isochrone_wkb_udf