# core/utils/utils_execution.py
# VERSION ID: 04

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import duckdb

from core.telemetry_docker import (
    _ensure_telemetry_daemon,
    format_dual_docker_telemetry,
    get_docker_stats,
    get_system_cpu,
)
from core.utils.utils_dag_routing import (
    get_stage_dir_name,
    get_stage_run_dir,
    resolve_dependencies,
    trigger_continuous_audits,
)

logger = logging.getLogger(__name__)

__all__ = [
    "_ensure_telemetry_daemon",
    "get_docker_stats",
    "get_system_cpu",
    "format_dual_docker_telemetry",
    "log_perf",
    "execute_concurrent_batch",
    "get_max_threads",
    "get_stage_dir_name",
    "get_stage_run_dir",
    "resolve_dependencies",
    "trigger_continuous_audits",
]


def log_perf(
    stage: str, start_time: float, context_id: str, conn: Optional[Any] = None
) -> float:
    elapsed = time.time() - start_time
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
    return time.time()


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


def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])