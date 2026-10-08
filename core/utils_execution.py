# core/utils_execution.py
# VERSION ID: 06
import logging
import time
import psutil
from typing import Optional, Any

logger = logging.getLogger(__name__)

def log_perf(stage: str, start_time: float, context_id: str, conn: Optional[Any] = None) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-23] Anti-OOM: Mixed monitoring (OS RAM + DuckDB Buffer Manager).
    """
    elapsed = time.time() - start_time
    mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
    
    db_mem_str = ""
    if conn is not None:
        try:
            # Introspection interne du Buffer Manager de DuckDB
            res = conn.execute("SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2").fetchall()
            if res:
                details = [f"{tag}: {m_bytes / (1024*1024):.1f}MB" for tag, m_bytes in res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass

    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | OS RAM: {mem_mb:.1f} MB{db_mem_str}")
    return time.time()