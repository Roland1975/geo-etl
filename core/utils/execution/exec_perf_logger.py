# core/utils/execution/exec_perf_logger.py
# VERSION ID: 05

from contextlib import contextmanager
import logging
from pathlib import Path
import threading
import time
from typing import Any, Dict, Iterator, Optional
import duckdb

from core.telemetry_docker import (
    _ACTIVE_SUBSTEP_STACK,
    _STATS_LOCK,
    format_dual_docker_telemetry,
    record_heartbeat_sqlite,
    reset_docker_peaks,
)
from core.utils.execution.exec_progress_tracker import ProgressTracker

logger = logging.getLogger(__name__)


def log_perf(
    stage: str, start_time: float, context_id: str, conn: Optional[Any] = None
) -> float:
    elapsed = time.time() - start_time
    record_heartbeat_sqlite(context_id, context_id, stage, round(elapsed, 2))
    telemetry_str = format_dual_docker_telemetry()
    db_mem_str = ""
    if conn is not None and callable(getattr(conn, "execute", None)):
        try:
            mem_sql = (
                "SELECT tag, memory_usage_bytes FROM duckdb_memory() "
                "ORDER BY memory_usage_bytes DESC LIMIT 2"
            )
            res = conn.execute(mem_sql).fetchall()
            if isinstance(res, list) and res:
                details = [f"{tag}: {m_bytes / (1024 * 1024):.1f}MB" for tag, m_bytes in res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except (duckdb.Error, TypeError, ValueError) as e:
            logger.debug(f"DuckDB memory probe skipped for {context_id}: {e}")
    logger.info(
        f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | {telemetry_str}{db_mem_str}"
    )
    reset_docker_peaks()
    return time.time()


@contextmanager
def heartbeat_monitor(
    stage: str,
    context_id: str,
    interval_sec: float = 5.0,
    tracker: Optional[ProgressTracker] = None,
    run_dir: Optional[Path] = None,
) -> Iterator[None]:
    """[GLOBAL-ARC-46] Periodic 5s heartbeat writer into telemetry.sqlite with nested sub-step support."""
    reset_docker_peaks()
    stop_evt = threading.Event()
    t0 = time.time()
    stack_item = (context_id, stage, tracker)
    with _STATS_LOCK:
        is_root = len(_ACTIVE_SUBSTEP_STACK) == 0
        _ACTIVE_SUBSTEP_STACK.append(stack_item)
    record_heartbeat_sqlite(context_id, context_id, stage, 0.0, tracker=tracker, run_dir=run_dir)
    hb_thread: Optional[threading.Thread] = None

    def _beat() -> None:
        while not stop_evt.wait(interval_sec):
            elapsed = round(time.time() - t0, 2)
            with _STATS_LOCK:
                cur_ctx, cur_stage, cur_tracker = (
                    _ACTIVE_SUBSTEP_STACK[-1]
                    if _ACTIVE_SUBSTEP_STACK
                    else (context_id, stage, tracker)
                )
            record_heartbeat_sqlite(
                cur_ctx, cur_ctx, cur_stage, elapsed, tracker=cur_tracker, run_dir=run_dir
            )

    if is_root:
        hb_thread = threading.Thread(target=_beat, name=f"hb_{context_id}", daemon=True)
        hb_thread.start()
    try:
        yield
    finally:
        if hb_thread is not None:
            stop_evt.set()
            hb_thread.join(timeout=0.2)
        record_heartbeat_sqlite(
            context_id, context_id, stage, round(time.time() - t0, 2), tracker=tracker, run_dir=run_dir
        )
        with _STATS_LOCK:
            if stack_item in _ACTIVE_SUBSTEP_STACK:
                for idx in range(len(_ACTIVE_SUBSTEP_STACK) - 1, -1, -1):
                    if _ACTIVE_SUBSTEP_STACK[idx] == stack_item:
                        _ACTIVE_SUBSTEP_STACK.pop(idx)
                        break
            elif _ACTIVE_SUBSTEP_STACK:
                _ACTIVE_SUBSTEP_STACK.pop()


def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])
