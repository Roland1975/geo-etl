# core/utils_execution.py
# VERSION ID: 07
import logging
import time
from typing import Optional, Any

from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


def log_perf(stage: str, start_time: float, context_id: str, conn: Optional[Any] = None) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-46] Real-time Docker Socket Telemetry (geo-etl & valhalla) + DuckDB Buffer Manager introspection.
    """
    elapsed = time.time() - start_time
    telemetry_str = format_dual_docker_telemetry()

    db_mem_str = ""
    if conn is not None:
        try:
            res = conn.execute(
                "SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2"
            ).fetchall()
            if res:
                details = [f"{tag}: {m_bytes / (1024 * 1024):.1f}MB" for tag, m_bytes in res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass

    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | {telemetry_str}{db_mem_str}")
    return time.time()