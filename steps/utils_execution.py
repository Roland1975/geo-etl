# steps/utils_execution.py
# VERSION ID: 06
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

def resolve_dependencies(config: Dict[str, Any], run_dir: Path, alias_name: str) -> Dict[str, Path]:
    """
    [REG-GEN-SRC-01] Data Routing Strategy (DAG 1A).
    Resolves dependencies dynamically into a dictionary of paths mapped by upstream alias.
    """
    inputs_dict: Dict[str, Path] = {}
    depends_on_key = f"{alias_name}.depends_on"
    
    if depends_on_key not in config:
        return inputs_dict
        
    dependencies = config[depends_on_key]
    if not isinstance(dependencies, list):
        raise TypeError(f"[GLOBAL-ARC-25] '{depends_on_key}' must be a strictly evaluated list.")
        
    for dep in dependencies:
        routing_key = f"{alias_name}.load_{dep}_current_run"
        try:
            use_current = bool(config[routing_key])
        except KeyError:
            raise KeyError(f"[GLOBAL-ARC-25] Missing routing strategy key: {routing_key}")
        
        if use_current:
            inputs_dict[dep] = run_dir / dep
        else:
            fallback_key = f"{dep}.fallback_dir"
            try:
                fallback_dir = Path(str(config[fallback_key]))
            except KeyError:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {fallback_key}")
            
            logger.info(f"   🔄 Fallback Routing Activated for {dep}: Reading from {fallback_dir}")
            inputs_dict[dep] = fallback_dir
            
    return inputs_dict

def resolve_step_input_dir(config: Dict[str, Any], run_dir: Path, current_step_id: int, dependency_step_id: int, custom_fallback_key: str = "") -> Path:
    """
    [LEGACY BRIDGE] - Maintient la compatibilité avec les anciens scripts step_X.py 
    en attendant leur renommage complet lors de la Micro-Itération 2.
    """
    current_run_key = f"step_{current_step_id}.load_step_{dependency_step_id}_current_run"
    fallback_key = custom_fallback_key if custom_fallback_key else f"step_{current_step_id}.in_fallback_dir"
    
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
    from steps.utils_audit import export_step_audit_yaml, generate_txt_audit_step
    
    conn_audit = get_duckdb_connection(config, context_id=f"audit_step_{step_id}")
    try:
        audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id=step_id)
        logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
    finally:
        conn_audit.close()
        
    yaml_path = export_step_audit_yaml(config, run_dir, step_id, exported_files)
    logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")