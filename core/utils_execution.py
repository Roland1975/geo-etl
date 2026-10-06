# core/utils_execution.py
# VERSION ID: 05
import logging
import time
import psutil

logger = logging.getLogger(__name__)

def log_perf(stage: str, start_time: float, context_id: str) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralized performance tracking to prevent method duplication across StepXProcessors.
    """
    elapsed = time.time() - start_time
    mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
    return time.time()