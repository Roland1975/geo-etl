# core/udfs_valhalla_io.py
# VERSION ID: 04

import json
import logging
from typing import Callable, Any, Dict, Optional, List
import pyarrow as pa
import shapely
import shapely.geometry
import shapely.wkb

from core.udfs_h3_indexing import _iter_atomic_geoms

logger = logging.getLogger(__name__)


def _sanitize_polygonal_geom(geom_shape: Any) -> Optional[bytes]:
    """
    Ensures the Valhalla shape is topologically valid and strictly polygonal
    before WKB serialization so downstream ST_MakeValid never degrades into a GeometryCollection.
    """
    if geom_shape is None or geom_shape.is_empty:
        return None
    if not geom_shape.is_valid and hasattr(shapely, "make_valid"):
        geom_shape = shapely.make_valid(geom_shape)
    polys = [g for g in _iter_atomic_geoms(geom_shape) if g.geom_type == "Polygon" and not g.is_empty]
    if not polys:
        return None
    clean_geom = polys[0] if len(polys) == 1 else shapely.geometry.MultiPolygon(polys)
    return shapely.wkb.dumps(clean_geom)


def build_valhalla_isochrone_udf(
    api_url: str,
    smoothing_profiles: Dict[str, Any],
    progress_callback: Optional[Callable[[str, int, int], None]] = None,
    timeout_sec: int = 30,
    transit_date_time: Optional[str] = None
) -> Callable[[pa.Array, pa.Array, pa.Array, pa.Array, pa.Array], pa.Array]:
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-49] Vectorized PyArrow UDF for Valhalla HTTP Calls.
    [GLOBAL-ARC-23] Anti-OOM: Converts GeoJSON to binary WKB immediately and returns pa.binary().
    [GLOBAL-ARC-25] Strict profile key access (Zero permissive .get()).
    [GLOBAL-ARC-39] Zero-Nested Threading: 1 synchronous HTTP session per worker.
    [REG-GEN-DAT-01] Injects deterministic reference date_time on transit routing calls.
    [REG-VAL-05] Routes pedestrian approach options (walking_speed, walkway_factor,
    max_hiking_difficulty, step_penalty) into costing_options.pedestrian when costing == 'transit'.
    """
    import requests
    from requests.adapters import HTTPAdapter

    pedestrian_transit_keys = {
        "walking_speed",
        "walkway_factor",
        "max_hiking_difficulty",
        "step_penalty"
    }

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

            if costing == "transit" and transit_date_time:
                req_payload["date_time"] = {"type": 1, "value": transit_date_time}

            if costing in smoothing_profiles and contour in smoothing_profiles[costing]:
                profile = smoothing_profiles[costing][contour]
                req_payload["denoise"] = float(profile["denoise"])
                req_payload["generalize"] = float(profile["generalize"])

            if custom_opts:
                if "costing_options" not in req_payload:
                    req_payload["costing_options"] = {}

                for k, v in custom_opts.items():
                    target_costing = (
                        "pedestrian"
                        if (costing == "transit" and k in pedestrian_transit_keys)
                        else costing
                    )
                    if target_costing not in req_payload["costing_options"]:
                        req_payload["costing_options"][target_costing] = {}
                    req_payload["costing_options"][target_costing][k] = v

            try:
                response = session.post(f"{api_url}/isochrone", json=req_payload, timeout=timeout_sec)
                response.raise_for_status()
                data = response.json()
                features = data["features"] if "features" in data else []
                if features:
                    geom_shape = shapely.geometry.shape(features[0]["geometry"])
                    results.append(_sanitize_polygonal_geom(geom_shape))
                else:
                    results.append(None)
            except Exception:
                results.append(None)

        if len(lons) > 0 and progress_callback is not None:
            progress_callback(costings[0] if costings else "unknown", contours[0] if contours else 0, len(lons))

        session.close()
        return pa.array(results, type=pa.binary())

    return valhalla_isochrone_wkb_udf