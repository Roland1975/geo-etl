# steps/utils_execution.py
# VERSION ID: 03
import logging
from typing import Callable, List, Tuple, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

logger = logging.getLogger(__name__)

def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int) -> int:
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

def get_max_threads(config: Dict[str, Any]) -> int:
    """
    [GLOBAL-ARC-25] Strict Config Enforcement.
    Retrieves the global maximum threads without any permissive default fallback.
    Throws a KeyError immediately if 'global.max_threads' is missing from the INI.
    """
    return int(config["global.max_threads"])

def resolve_step_input_dir(config: Dict[str, Any], run_dir: Path, current_step_id: int, dependency_step_id: int, custom_fallback_key: str = "") -> Path:
    """
    [REG-GEN-SRC-01] Data Routing Strategy.
    Dynamically resolves the input directory based on the strict INI fallback definitions.
    """
    current_run_key = f"step_{current_step_id}.load_step_{dependency_step_id}_current_run"
    fallback_key = custom_fallback_key if custom_fallback_key else f"step_{current_step_id}.in_fallback_dir"
    
    # [GLOBAL-ARC-25] Strict lookup via Dict access
    use_current = bool(config[current_run_key])
    
    if use_current:
        return run_dir / f"step_{dependency_step_id}"
    else:
        fallback_dir = Path(str(config[fallback_key]))
        logger.info(f"   🔄 Fallback Routing Activated: Reading from {fallback_dir}")
        return fallback_dir

def trigger_continuous_audits(config: Dict[str, Any], run_dir: Path, step_id: str, exported_files: List[Path]) -> None:
    """
    [TOOL-AUDIT-00] & [TOOL-AUDIT-02/05] Code Deduplication.
    Centralizes the generation of TXT and YAML audits for all steps.
    Instantiates an isolated DuckDB connection explicitly for the auditing phase.
    """
    if not exported_files:
        return
        
    from core.engine import get_duckdb_connection
    from core.utils_execution import generate_txt_audit_step
    from steps.utils_audit import export_step_audit_yaml
    
    conn_audit = get_duckdb_connection(config, context_id=f"audit_step_{step_id}")
    try:
        audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id=step_id)
        logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
    finally:
        conn_audit.close()
        
    yaml_path = export_step_audit_yaml(config, run_dir, step_id, exported_files)
    logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")