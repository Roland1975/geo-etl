# core/utils/execution/exec_batch_runner.py

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)
_THREAD_LOCAL = threading.local()
_SESSION_LOCK = threading.Lock()
_ACTIVE_SESSIONS: List[requests.Session] = []
_IN_FLIGHT_LOCK = threading.Lock()
_URL_IN_FLIGHT: Dict[str, int] = {}


def get_thread_valhalla_session(pool_size: int = 8, close_all: bool = False) -> requests.Session:
    """[REG-VAL-05] & [GLOBAL-ARC-23] Returns a thread-local Keep-Alive requests.Session or closes all tracked sessions."""
    sess: Optional[requests.Session] = getattr(_THREAD_LOCAL, "valhalla_session", None)
    if close_all:
        with _SESSION_LOCK:
            sessions_to_close = list(_ACTIVE_SESSIONS)
            _ACTIVE_SESSIONS.clear()
        for s in sessions_to_close:
            setattr(s, "_closed", True)
            try:
                s.close()
            except (OSError, RuntimeError, requests.RequestException) as close_err:
                logger.warning(
                    f"[GLOBAL-ARC-23] [REG-VAL-05] Non-fatal error while closing Valhalla HTTP session: {close_err}"
                )
        if hasattr(_THREAD_LOCAL, "valhalla_session"):
            delattr(_THREAD_LOCAL, "valhalla_session")
        if sess is None:
            sess = requests.Session()
            sess.close()
            setattr(sess, "_closed", True)
        return sess
    if sess is None or getattr(sess, "_closed", False):
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        setattr(sess, "_closed", False)
        with _SESSION_LOCK:
            _ACTIVE_SESSIONS.append(sess)
        _THREAD_LOCAL.valhalla_session = sess
    return sess


def execute_concurrent_batch(
    tasks: List[Tuple[Callable, Tuple, str]], max_workers: int
) -> int:
    total_saved = 0
    executor = ThreadPoolExecutor(max_workers=max_workers)
    aborted = False
    try:
        futures_map = {
            executor.submit(func, *args): task_name for func, args, task_name in tasks
        }
        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                aborted = True
                logger.error(f"Critical failure while processing task '{task_name}': {str(e)}")
                logger.warning(
                    "🚨 [GLOBAL-ARC-27] Cancelling pending threads to prevent cascading OOM..."
                )
                for f in futures_map.keys():
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                if isinstance(e, ValueError):
                    raise ValueError(f"[GLOBAL-ARC-27] {e}") from e
                raise RuntimeError(
                    f"[GLOBAL-ARC-27] Critical failure while processing task '{task_name}': {e}"
                ) from e
    finally:
        try:
            if not aborted:
                executor.shutdown(wait=True)
        finally:
            get_thread_valhalla_session(close_all=True)
    return total_saved


def write_valhalla_chunk_parquet(
    chunk_path: Path,
    rows: List[Tuple[int, int, str, int, int]],
    row_group_size: int,
    origin_col: str = "origin_res11",
) -> int:
    """[GLOBAL-ARC-43] Streams a batch of Valhalla edges to a ZSTD-compressed Parquet chunk."""
    tbl = pa.Table.from_pydict({
        origin_col: pa.array([r[0] for r in rows], type=pa.int64()),
        "target_res11": pa.array([r[1] for r in rows], type=pa.int64()),
        "mode": pa.array([r[2] for r in rows], type=pa.string()),
        "travel_time_sec": pa.array([r[3] for r in rows], type=pa.int32()),
        "network_dist_m": pa.array([r[4] for r in rows], type=pa.int32()),
    })
    pq.write_table(tbl, chunk_path.as_posix(), compression="zstd", row_group_size=row_group_size)
    return len(rows)


def call_valhalla_matrix_batch(
    api_urls: Union[str, Sequence[str]],
    mode: str,
    sources: List[Tuple[int, float, float]],
    targets: List[Tuple[int, float, float]],
    timeout_sec: int,
    src_step: int,
    tgt_step: int,
    batch_idx: int = 0,
    skip_self_loop: bool = True,
    include_unreachable: bool = False,
    negative_cache_error_codes: Optional[Sequence[int]] = None,
    max_eff_src_step: Optional[int] = None,
    fail_on_exhausted: bool = False,
    *, max_retry_rounds: int = 0, retry_backoff_sec: float = 1.0,
) -> List[Tuple[int, int, str, int, int]]:
    """[REG-VAL-05], [REG-VAL-09] & [REG-VAL-11] Queries Valhalla /sources_to_targets using least-in-flight with Round-Robin tie-breaker."""
    if include_unreachable and not negative_cache_error_codes:
        raise ValueError(
            "[REG-VAL-11] [GLOBAL-ARC-25] negative_cache_error_codes is required when include_unreachable=True."
        )
    if max_eff_src_step is not None and int(max_eff_src_step) < 1:
        raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] max_eff_src_step must be >= 1, got {max_eff_src_step}.")
    if isinstance(max_retry_rounds, bool) or int(max_retry_rounds) < 0:
        raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] max_retry_rounds must be >= 0, got {max_retry_rounds!r}.")
    if isinstance(retry_backoff_sec, bool) or not (float(retry_backoff_sec) >= 0.0):
        raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] retry_backoff_sec must be >= 0.0, got {retry_backoff_sec!r}.")
    retry_rounds, backoff_base = int(max_retry_rounds), float(retry_backoff_sec)
    eff_cap = max(1, src_step, int(max_eff_src_step) if max_eff_src_step is not None else src_step * 2)
    neg_codes = {int(c) for c in negative_cache_error_codes} if negative_cache_error_codes else set()
    raw_urls = [api_urls] if isinstance(api_urls, str) else list(api_urls)
    urls = [str(u).strip().rstrip("/") for u in raw_urls if str(u).strip()]
    if not urls:
        raise ValueError("[REG-VAL-05] [GLOBAL-ARC-25] Empty valhalla_api_urls list.")
    req_timeout = (min(5, timeout_sec), timeout_sec)
    session = get_thread_valhalla_session(max(4, len(urls) * 2))
    rows: List[Tuple[int, int, str, int, int]] = []
    sub_idx = batch_idx
    for t_start in range(0, len(targets), tgt_step):
        t_chunk = targets[t_start : t_start + tgt_step]
        eff_src_step = max(
            1, min(eff_cap, max(src_step, min(len(sources), (src_step * tgt_step) // max(1, len(t_chunk)))))
        )
        for s_start in range(0, len(sources), eff_src_step):
            s_chunk = sources[s_start : s_start + eff_src_step]
            if skip_self_loop and len(s_chunk) == 1 and len(t_chunk) == 1 and s_chunk[0][0] == t_chunk[0][0]:
                continue
            payload: Dict[str, Any] = {
                "sources": [{"lat": s[2], "lon": s[1]} for s in s_chunk],
                "targets": [{"lat": t[2], "lon": t[1]} for t in t_chunk],
                "costing": mode,
            }
            matrix = None
            unreach_400 = False
            got_terminal_http = False
            for retry_round in range(retry_rounds + 1):
                if retry_round > 0:
                    sleep_s = backoff_base * retry_round
                    logger.warning(f"[REG-VAL-09] [REG-VAL-05] Retrying Valhalla /sources_to_targets (round {retry_round}/{retry_rounds}, backoff={sleep_s:.2f}s, {mode}, sub_idx={sub_idx})")
                    if sleep_s > 0.0:
                        time.sleep(sleep_s)
                tried_urls: Set[str] = set()
                for attempt in range(len(urls)):
                    base_pos = (sub_idx + attempt) % len(urls)
                    cand_urls = [u for off in range(len(urls)) if (u := urls[(base_pos + off) % len(urls)]) not in tried_urls]
                    if not cand_urls:
                        break
                    with _IN_FLIGHT_LOCK:
                        target_url = cand_urls[0]
                        min_load = _URL_IN_FLIGHT.get(target_url, 0)
                        for cand_u in cand_urls[1:]:
                            cand_load = _URL_IN_FLIGHT.get(cand_u, 0)
                            if cand_load < min_load:
                                target_url, min_load = cand_u, cand_load
                        _URL_IN_FLIGHT[target_url] = min_load + 1
                    tried_urls.add(target_url)
                    try:
                        resp = session.post(f"{target_url}/sources_to_targets", json=payload, timeout=req_timeout)
                        try:
                            if resp.status_code == 200:
                                body = resp.json()
                                if not isinstance(body, dict):
                                    raise ValueError(f"[REG-VAL-05] Non-dict Valhalla JSON payload: {type(body).__name__}")
                                matrix = body.get("sources_to_targets", [])
                                got_terminal_http = True
                                break
                            if resp.status_code == 400:
                                try:
                                    body_400 = resp.json()
                                    unreach_400 = isinstance(body_400, dict) and body_400.get("error_code") in neg_codes
                                except ValueError:
                                    unreach_400 = False
                                got_terminal_http = True
                                break
                            logger.warning(
                                f"[REG-VAL-05] Valhalla /sources_to_targets HTTP {resp.status_code} on {target_url} "
                                f"({mode}, attempt {attempt + 1}/{len(urls)})"
                            )
                        finally:
                            resp.close()
                    except (requests.RequestException, ValueError) as req_err:
                        logger.warning(
                            f"[REG-VAL-05] Valhalla endpoint {target_url} failed ({mode}, attempt {attempt + 1}/{len(urls)}): {req_err}"
                        )
                    finally:
                        with _IN_FLIGHT_LOCK:
                            rem = _URL_IN_FLIGHT.get(target_url, 1) - 1
                            if rem > 0:
                                _URL_IN_FLIGHT[target_url] = rem
                            else:
                                _URL_IN_FLIGHT.pop(target_url, None)
                if got_terminal_http:
                    break
            if not got_terminal_http:
                if fail_on_exhausted:
                    logger.error(
                        f"[REG-VAL-05] [GLOBAL-ARC-27] Valhalla /sources_to_targets exhausted all {len(urls)} instance(s) "
                        f"after {retry_rounds + 1} round(s) ({mode}, sub_idx={sub_idx}, srcs={len(s_chunk)}, tgts={len(t_chunk)})."
                    )
                    raise RuntimeError(
                        f"[REG-VAL-05] [GLOBAL-ARC-27] Valhalla /sources_to_targets exhausted all {len(urls)} instance(s) "
                        f"after {retry_rounds + 1} round(s) ({mode}, sub_idx={sub_idx}, srcs={len(s_chunk)}, tgts={len(t_chunk)})."
                    )
                logger.warning(
                    f"[REG-VAL-05] Valhalla /sources_to_targets exhausted all {len(urls)} instance(s) "
                    f"after {retry_rounds + 1} round(s) ({mode}, sub_idx={sub_idx}, srcs={len(s_chunk)}, tgts={len(t_chunk)})."
                )
            sub_idx += 1
            if not matrix:
                if include_unreachable and unreach_400:
                    for s_item in s_chunk:
                        orig_id, allowed_tgts = s_item[0], s_item[3] if len(s_item) > 3 else None
                        for t_item in t_chunk:
                            tgt_id = t_item[0]
                            if (not skip_self_loop or orig_id != tgt_id) and (allowed_tgts is None or tgt_id in allowed_tgts):
                                rows.append((orig_id, tgt_id, mode, -1, -1))
                continue
            for s_idx, row_list in enumerate(matrix):
                s_item = s_chunk[s_idx]
                orig_id = s_item[0]
                allowed_tgts = s_item[3] if len(s_item) > 3 else None
                for entry in row_list:
                    t_idx, t_sec, d_km = entry.get("to_index"), entry.get("time"), entry.get("distance")
                    if t_idx is None:
                        continue
                    tgt_id = t_chunk[int(t_idx)][0]
                    if (skip_self_loop and orig_id == tgt_id) or (allowed_tgts is not None and tgt_id not in allowed_tgts):
                        continue
                    if t_sec is not None and int(t_sec) >= 0:
                        rows.append(
                            (orig_id, tgt_id, mode, int(t_sec), int(round(float(d_km or 0.0) * 1000.0)))
                        )
                    elif include_unreachable:
                        rows.append((orig_id, tgt_id, mode, -1, -1))
    return rows
