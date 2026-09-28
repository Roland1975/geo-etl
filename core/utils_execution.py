# core/utils_execution.py
# VERSION ID: UTL43
import logging
import time
import psutil
from typing import Dict, Any, Callable, List, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.engine import get_duckdb_connection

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

def trigger_qgis_generation(config: Dict[str, Any], context_id: str, init_kwargs: Dict[str, Any], execute_method: str, execute_args: Tuple) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [UI-QGIS-12] Orchestration Hook Enforcement.
    Safely centralizes the instantiation, execution, and cleanup of the QGIS Workspace Generator.
    """
    from core.qgis_workspaces import QGISWorkspaceGenerator
    
    logger.info(f"Generating QGIS Workspace Hook for {context_id}...")
    conn_qgis = get_duckdb_connection(config, context_id=context_id)
    
    try:
        generator = QGISWorkspaceGenerator(conn=conn_qgis, **init_kwargs)
        method = getattr(generator, execute_method, None)
        
        if method is not None:
            files_generated = method(*execute_args)
            if isinstance(files_generated, int):
                logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS workspace(s).")
                return files_generated
            return 1
        else:
            logger.warning(f"QGISWorkspaceGenerator.{execute_method} method not yet implemented. Skipping UI generation.")
            return 0
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspace for {context_id}: {e}")
        raise e
    finally:
        conn_qgis.close()