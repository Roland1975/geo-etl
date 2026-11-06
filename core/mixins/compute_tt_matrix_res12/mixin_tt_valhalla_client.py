# core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py
# VERSION ID: 02

import logging
from typing import Any, Dict, List, Tuple
import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)


class TtMatrixValhallaClientMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-39] Synchronous HTTP client helpers querying Valhalla
    /sources_to_targets and /route for H3 Res 12 travel-time matrices.
    """
    config: Dict[str, Any]

    def _call_valhalla_matrix_batch(
        self,
        api_url: str,
        mode: str,
        sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]],
        timeout_sec: int,
        src_step: int,
        tgt_step: int,
    ) -> List[Tuple[int, int, str, int, int]]:
        """
        1. Slices sources and targets into sub-windows respecting Valhalla max_matrix_locations.
        2. Queries /sources_to_targets and returns (origin_id, target_id, mode, time_s, dist_m).
        """
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        rows: List[Tuple[int, int, str, int, int]] = []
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
                    try:
                        resp = session.post(f"{api_url}/sources_to_targets", json=payload, timeout=timeout_sec)
                        if resp.status_code != 200:
                            continue
                        matrix = resp.json().get("sources_to_targets", [])
                    except requests.RequestException as req_err:
                        logger.debug(f"[REG-VAL-05] Valhalla matrix batch skipped ({mode}): {req_err}")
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
    def _probe_valhalla_transit_vs_auto_routes(
        api_url: str,
        transit_dt: str,
        parent_origins: List[Tuple[int, float, float]],
        hub_lat: float,
        hub_lon: float,
        timeout_sec: int,
    ) -> List[Tuple[int, int, int, float]]:
        """
        1. Queries /route in auto and multimodal from each Res 9 anchor to the central hub.
        2. Returns (parent_res9, tt_transit_s, tt_auto_s, tc_vs_car_ratio).
        """
        session = requests.Session()
        out: List[Tuple[int, int, int, float]] = []
        try:
            for p_res9, lon, lat in parent_origins:
                auto_p: Dict[str, Any] = {"locations": [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}], "costing": "auto"}
                tc_p: Dict[str, Any] = {"locations": [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}], "costing": "multimodal", "date_time": {"type": 1, "value": transit_dt}}
                try:
                    r_auto = session.post(f"{api_url}/route", json=auto_p, timeout=timeout_sec)
                    r_tc = session.post(f"{api_url}/route", json=tc_p, timeout=timeout_sec)
                    if r_auto.status_code == 200 and r_tc.status_code == 200:
                        t_auto = int(round(float(r_auto.json().get("trip", {}).get("summary", {}).get("time", 0))))
                        t_tc = int(round(float(r_tc.json().get("trip", {}).get("summary", {}).get("time", 0))))
                        if t_auto > 0 and t_tc > 0:
                            out.append((p_res9, t_tc, t_auto, round(t_tc / float(t_auto), 2)))
                except requests.RequestException:
                    continue
        finally:
            session.close()
        return out
