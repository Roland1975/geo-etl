# tools/mixins/build_valhalla_isochrones/mixin_iso_fetcher.py

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple
import requests
import shapely.geometry

from core.utils.execution.exec_batch_runner import get_thread_valhalla_session

logger = logging.getLogger(__name__)


class IsoFetcherMixin:
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-27] Concurrent Round-Robin HTTP /isochrone fetcher mixin."""

    @staticmethod
    def build_isochrone_payload(
        lat: float, lon: float, profile: Dict[str, Any], transit_dt: str
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "locations": [{"lat": float(lat), "lon": float(lon)}],
            "costing": str(profile["costing"]),
            "contours": [{"time": int(c)} for c in profile["contours"]],
            "polygons": True,
            "denoise": float(profile["denoise"]),
            "generalize": float(profile["generalize"]),
            "costing_options": dict(profile["costing_options"]),
        }
        dt_type = int(profile["date_time_type"])
        if dt_type > 0:
            payload["date_time"] = {"type": dt_type, "value": transit_dt}
        return payload

    @classmethod
    def _fetch_single_origin_wkb(
        cls: Any,
        api_urls: Sequence[str],
        origin_item: Tuple[int, float, float],
        profile: Dict[str, Any],
        transit_dt: str,
        timeout_sec: int,
        req_idx: int,
    ) -> Tuple[List[Tuple[int, str, int, bytes]], bool, bool]:
        if not api_urls:
            raise ValueError("[REG-VAL-12] [GLOBAL-ARC-25] Empty api_urls list.")
        origin_h3, lat, lon = origin_item
        mode = str(profile["mode"])
        payload = cls.build_isochrone_payload(lat, lon, profile, transit_dt)
        n_urls = len(api_urls)
        sess = get_thread_valhalla_session(pool_size=max(8, n_urls * 4))
        last_err = ""

        for attempt in range(n_urls):
            base_url = str(api_urls[(req_idx + attempt) % n_urls]).rstrip("/")
            try:
                resp = sess.post(f"{base_url}/isochrone", json=payload, timeout=timeout_sec)
            except requests.RequestException as exc:
                last_err = f"{base_url} request error: {exc}"
                continue

            try:
                if resp.status_code == 400:
                    return [], False, True

                if resp.status_code == 200:
                    data = resp.json()
                    features = data.get("features", []) if isinstance(data, dict) else []
                    rows: List[Tuple[int, str, int, bytes]] = []
                    for feat in features:
                        if not isinstance(feat, dict):
                            continue
                        geom_dict = feat.get("geometry")
                        props = feat.get("properties") or {}
                        contour_raw = props.get("contour")
                        if not geom_dict or contour_raw is None:
                            continue
                        geom = shapely.geometry.shape(geom_dict)
                        if geom.is_empty:
                            continue
                        rows.append((origin_h3, mode, int(round(float(contour_raw))), geom.wkb))
                    return rows, True, False

                last_err = f"{base_url} HTTP {resp.status_code}: {str(resp.text)[:200]}"
            finally:
                resp.close()

        tagged_msg = (
            f"[REG-VAL-12] [GLOBAL-ARC-27] Valhalla /isochrone failed on all {n_urls} instance(s) "
            f"for origin={origin_h3} mode={mode}: {last_err}"
        )
        logger.error(tagged_msg)
        raise RuntimeError(tagged_msg)

    @classmethod
    def fetch_isochrone_wkb_chunk(
        cls: Any,
        api_urls: Sequence[str],
        origin_chunk: Sequence[Tuple[int, float, float]],
        profile: Dict[str, Any],
        transit_dt: str,
        timeout_sec: int,
        http_workers: int,
        base_idx: int,
        http_pool: Optional[ThreadPoolExecutor] = None,
    ) -> Tuple[List[Tuple[int, str, int, bytes]], List[int], int]:
        if not origin_chunk:
            return [], [], 0
        wkb_rows: List[Tuple[int, str, int, bytes]] = []
        succeeded_origins: List[int] = []
        skipped_400 = 0
        own_pool = http_pool is None
        pool: ThreadPoolExecutor = (
            http_pool
            if http_pool is not None
            else ThreadPoolExecutor(max_workers=max(1, min(int(http_workers), len(origin_chunk))))
        )
        aborted = False
        try:
            futs = {
                pool.submit(
                    cls._fetch_single_origin_wkb,
                    api_urls,
                    item,
                    profile,
                    transit_dt,
                    timeout_sec,
                    base_idx + offset,
                ): item[0]
                for offset, item in enumerate(origin_chunk)
            }
            for fut in as_completed(futs):
                orig_id = futs[fut]
                try:
                    rows, ok, was_400 = fut.result()
                except Exception as exc:
                    aborted = True
                    for pending in futs:
                        pending.cancel()
                    if own_pool:
                        pool.shutdown(wait=False, cancel_futures=True)
                    tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] /isochrone chunk failed at origin={orig_id}: {exc}"
                    logger.error(tagged_msg)
                    raise RuntimeError(tagged_msg) from exc
                if was_400:
                    skipped_400 += 1
                elif ok:
                    succeeded_origins.append(orig_id)
                    wkb_rows.extend(rows)
        finally:
            if own_pool:
                try:
                    if not aborted:
                        pool.shutdown(wait=True)
                finally:
                    get_thread_valhalla_session(close_all=True)
        return wkb_rows, succeeded_origins, skipped_400
