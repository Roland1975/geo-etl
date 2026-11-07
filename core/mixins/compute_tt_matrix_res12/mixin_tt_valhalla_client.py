# core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py
# VERSION ID: 04

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)


class TtMatrixValhallaClientMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-39] Synchronous HTTP client helpers querying Valhalla
    /sources_to_targets and parallel /route probes for H3 Res 12 travel-time matrices.
    """
    config: Dict[str, Any]

    def _call_valhalla_matrix_batch(
        self,
        api_urls: Union[str, Sequence[str]],
        mode: str,
        sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]],
        timeout_sec: int,
        src_step: int,
        tgt_step: int,
        batch_idx: int = 0,
    ) -> List[Tuple[int, int, str, int, int]]:
        """
        1. Slices sources and targets into sub-windows and routes via Round-Robin across api_urls.
        2. Queries /sources_to_targets with automatic failover if a secondary container is offline.
        """
        urls = [api_urls] if isinstance(api_urls, str) else [str(u) for u in api_urls if str(u).strip()]
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=len(urls), pool_maxsize=len(urls))
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        rows: List[Tuple[int, int, str, int, int]] = []
        sub_idx = batch_idx
        try:
            for s_start in range(0, len(sources), src_step):
                s_chunk = sources[s_start : s_start + src_step]
                for t_start in range(0, len(targets), tgt_step):
                    t_chunk = targets[t_start : t_start + tgt_step]
                    payload: Dict[str, Any] = {
                        "sources": [{"lat": s[2], "lon": s[1]} for s in s_chunk],
                        "targets": [{"lat": t[2], "lon": t[1]} for t in t_chunk],
                        "costing": mode,
                    }
                    matrix = None
                    for attempt in range(len(urls)):
                        target_url = urls[(sub_idx + attempt) % len(urls)]
                        try:
                            resp = session.post(f"{target_url}/sources_to_targets", json=payload, timeout=timeout_sec)
                            if resp.status_code == 200:
                                matrix = resp.json().get("sources_to_targets", [])
                                break
                        except requests.RequestException as req_err:
                            logger.debug(f"[REG-VAL-05] Valhalla endpoint {target_url} skipped ({mode}): {req_err}")
                    sub_idx += 1
                    if not matrix:
                        continue
                    for s_idx, row_list in enumerate(matrix):
                        orig_id = s_chunk[s_idx][0]
                        for entry in row_list:
                            t_idx, t_sec, d_km = entry.get("to_index"), entry.get("time"), entry.get("distance")
                            if t_idx is not None and t_sec is not None and int(t_sec) >= 0:
                                rows.append((orig_id, t_chunk[int(t_idx)][0], mode, int(t_sec), int(round(float(d_km or 0.0) * 1000.0))))
        finally:
            session.close()
        return rows

    @staticmethod
    def _probe_single_parent_route(
        api_url: str,
        transit_dt: str,
        origin: Tuple[int, float, float],
        hub_lat: float,
        hub_lon: float,
        timeout_sec: int,
    ) -> Optional[Tuple[int, int, int, float]]:
        """1. Probes /route in auto and multimodal for a single parent Res 9 anchor."""
        p_res9, lon, lat = origin
        session = requests.Session()
        try:
            auto_p: Dict[str, Any] = {"locations": [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}], "costing": "auto"}
            tc_p: Dict[str, Any] = {"locations": [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}], "costing": "multimodal", "date_time": {"type": 1, "value": transit_dt}}
            r_auto = session.post(f"{api_url}/route", json=auto_p, timeout=timeout_sec)
            r_tc = session.post(f"{api_url}/route", json=tc_p, timeout=timeout_sec)
            if r_auto.status_code == 200 and r_tc.status_code == 200:
                t_auto = int(round(float(r_auto.json().get("trip", {}).get("summary", {}).get("time", 0))))
                t_tc = int(round(float(r_tc.json().get("trip", {}).get("summary", {}).get("time", 0))))
                if t_auto > 0 and t_tc > 0:
                    return (p_res9, t_tc, t_auto, round(t_tc / float(t_auto), 2))
        except requests.RequestException:
            return None
        finally:
            session.close()
        return None

    @classmethod
    def _probe_valhalla_transit_vs_auto_routes(
        cls,
        api_urls: Union[str, Sequence[str]],
        transit_dt: str,
        parent_origins: List[Tuple[int, float, float]],
        hub_lat: float,
        hub_lon: float,
        timeout_sec: int,
        max_workers: int = 8,
    ) -> List[Tuple[int, int, int, float]]:
        """1. Executes parallel /route probes across parent_origins using Round-Robin api_urls."""
        if not parent_origins:
            return []
        urls = [api_urls] if isinstance(api_urls, str) else [str(u) for u in api_urls if str(u).strip()]
        out: List[Tuple[int, int, int, float]] = []
        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            futs = [
                pool.submit(
                    cls._probe_single_parent_route,
                    urls[idx % len(urls)],
                    transit_dt, orig, hub_lat, hub_lon, timeout_sec,
                )
                for idx, orig in enumerate(parent_origins)
            ]
            for f in as_completed(futs):
                res = f.result()
                if res is not None:
                    out.append(res)
        return out
