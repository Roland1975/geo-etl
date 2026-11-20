# core/utils/execution/exec_batch_runner.py
# VERSION ID: 04

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)
_THREAD_LOCAL = threading.local()


def get_thread_valhalla_session(pool_size: int = 8) -> requests.Session:
    """[REG-VAL-05] Returns a thread-local Keep-Alive requests.Session mounted with HTTPAdapter."""
    sess: Optional[requests.Session] = getattr(_THREAD_LOCAL, "valhalla_session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        _THREAD_LOCAL.valhalla_session = sess
    return sess


def execute_concurrent_batch(
    tasks: List[Tuple[Callable, Tuple, str]], max_workers: int
) -> int:
    total_saved = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures_map = {
            executor.submit(func, *args): task_name for func, args, task_name in tasks
        }
        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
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
) -> List[Tuple[int, int, str, int, int]]:
    """[REG-VAL-05] & [REG-VAL-09] Queries Valhalla /sources_to_targets in Round-Robin across api_urls."""
    urls = [api_urls] if isinstance(api_urls, str) else [str(u) for u in api_urls if str(u).strip()]
    session = get_thread_valhalla_session(max(4, len(urls) * 2))
    rows: List[Tuple[int, int, str, int, int]] = []
    sub_idx = batch_idx
    for t_start in range(0, len(targets), tgt_step):
        t_chunk = targets[t_start : t_start + tgt_step]
        eff_src_step = max(
            1, max(src_step, min(len(sources), (src_step * tgt_step) // max(1, len(t_chunk))))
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
                s_item = s_chunk[s_idx]
                orig_id = s_item[0]
                allowed_tgts = s_item[3] if len(s_item) > 3 else None
                for entry in row_list:
                    t_idx, t_sec, d_km = entry.get("to_index"), entry.get("time"), entry.get("distance")
                    if t_idx is not None and t_sec is not None and int(t_sec) >= 0:
                        tgt_id = t_chunk[int(t_idx)][0]
                        if (not skip_self_loop or orig_id != tgt_id) and (
                            allowed_tgts is None or tgt_id in allowed_tgts
                        ):
                            rows.append(
                                (orig_id, tgt_id, mode, int(t_sec), int(round(float(d_km or 0.0) * 1000.0)))
                            )
    return rows
