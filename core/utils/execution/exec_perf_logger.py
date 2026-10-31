# core/utils/execution/exec_perf_logger.py
# VERSION ID: 01

import logging
import time
from typing import Any, Dict, Optional
import duckdb

from core.telemetry_docker import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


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


def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])