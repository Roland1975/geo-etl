# core/udfs/udfs_valhalla_io.py
# VERSION ID: 04

import json
import logging
from typing import Any, Callable, Dict, List, Optional
import pyarrow as pa
import shapely
import shapely.geometry
import shapely.wkb

from config.settings import CONFIG
from core.udfs.udfs_h3_indexing import _iter_atomic_geoms

logger = logging.getLogger(__name__)


def _sanitize_polygonal_geom(geom_shape: Any) -> Optional[bytes]:
    """Ensures the Valhalla shape is topologically valid and strictly polygonal before WKB serialization."""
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
    timeout_sec: Optional[int] = None,
    transit_date_time: Optional[str] = None
) -> Callable[[pa.Array, pa.Array, pa.Array, pa.Array, pa.Array], pa.Array]:
    """[GLOBAL-ARC-12], [GLOBAL-ARC-23], [GLOBAL-ARC-25], [GLOBAL-ARC-39] & [GLOBAL-ARC-49] Valhalla HTTP UDF."""
    import requests
    from requests.adapters import HTTPAdapter

    resolved_timeout = (
        int(timeout_sec)
        if timeout_sec is not None
        else int(CONFIG["build_isochrones.valhalla_timeout_sec"])
    )
    ped_keys = {"walking_speed", "walkway_factor", "max_hiking_difficulty", "step_penalty"}

    def valhalla_isochrone_wkb_udf(
        lon_col: pa.Array, lat_col: pa.Array, costing_col: pa.Array, contour_col: pa.Array, opts_col: pa.Array
    ) -> pa.Array:
        lons, lats = lon_col.to_pylist(), lat_col.to_pylist()
        costings, contours, opts = costing_col.to_pylist(), contour_col.to_pylist(), opts_col.to_pylist()
        results: List[Optional[bytes]] = []

        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        try:
            for i in range(len(lons)):
                lon, lat, costing, contour, opt_str = lons[i], lats[i], costings[i], contours[i], opts[i]
                if lon is None or lat is None or costing is None or contour is None:
                    results.append(None)
                    continue

                custom_opts = json.loads(opt_str) if opt_str else {}
                req_payload: Dict[str, Any] = {
                    "locations": [{"lat": lat, "lon": lon}],
                    "costing": costing,
                    "contours": [{"time": contour}],
                    "polygons": True,
                }
                if costing == "transit" and transit_date_time:
                    req_payload["date_time"] = {"type": 1, "value": transit_date_time}
                if costing in smoothing_profiles and contour in smoothing_profiles[costing]:
                    prof = smoothing_profiles[costing][contour]
                    req_payload["denoise"] = float(prof["denoise"])
                    req_payload["generalize"] = float(prof["generalize"])

                if custom_opts:
                    req_payload.setdefault("costing_options", {})
                    for k, v in custom_opts.items():
                        t_cost = "pedestrian" if (costing == "transit" and k in ped_keys) else costing
                        req_payload["costing_options"].setdefault(t_cost, {})[k] = v

                try:
                    resp = session.post(f"{api_url}/isochrone", json=req_payload, timeout=resolved_timeout)
                    resp.raise_for_status()
                except requests.RequestException as req_err:
                    logger.debug(f"Valhalla HTTP unreachable/off-network at ({lat}, {lon}): {req_err}")
                    results.append(None)
                    continue

                try:
                    data = resp.json()
                    features = data["features"] if "features" in data else []
                    results.append(
                        _sanitize_polygonal_geom(shapely.geometry.shape(features[0]["geometry"]))
                        if features else None
                    )
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Corrupted Valhalla JSON/Geometry payload: {e}")
                    raise RuntimeError(
                        f"[GLOBAL-ARC-27] Corrupted Valhalla JSON/Geometry payload: {e}"
                    ) from e

            if len(lons) > 0 and progress_callback is not None:
                progress_callback(costings[0] if costings else "unknown", contours[0] if contours else 0, len(lons))
        finally:
            session.close()

        return pa.array(results, type=pa.binary())
    
    return valhalla_isochrone_wkb_udf