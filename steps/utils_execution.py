# steps/utils_execution.py
# VERSION ID: 02
import logging
from typing import Callable, List, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)

def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int = 12) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralizes ThreadPoolExecutor loop logic across all pipeline steps.
    Enforces strict exception bubbling [GLOBAL-ARC-27].
    Returns the total count of successfully processed elements.
    """
    total_saved = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures_map = {}
        
        for func, args, task_name in tasks:
            future = executor.submit(func, *args)
            futures_map[future] = task_name
            
        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing task '{task_name}': {str(e)}")
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                raise e
                
    return total_saved