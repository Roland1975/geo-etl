# steps/utils_execution.py
# VERSION ID: 20
import logging
import time
from typing import Callable, List, Tuple, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.telemetry_docker import (
    _ensure_telemetry_daemon,
    get_docker_stats,
    get_system_cpu,
    format_dual_docker_telemetry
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
    "resolve_dependencies",
    "trigger_continuous_audits"
]


def log_perf(stage: str, start_time: float, context_id: str, conn: Optional[Any] = None) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-46] Real-Time Docker Cgroups Telemetry + DuckDB Buffer Manager introspection.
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


def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralizes ThreadPoolExecutor loop logic across pipeline aliases.
    [GLOBAL-ARC-27] Enforces strict exception bubbling and immediate task cancellation.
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
                logger.warning("🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                for f in futures_map.keys():
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                raise e

    return total_saved


def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])


def resolve_dependencies(config: Dict[str, Any], run_dir: Path, alias_name: str) -> Dict[str, Path]:
    """
    [REG-GEN-SRC-01] Resolves DAG input directories per alias.
    Supports local fallback overrides (<alias_name>.fallback_<dep>_dir) as well as upstream <dep>.fallback_dir.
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
            local_fallback_key = f"{alias_name}.fallback_{dep}_dir"
            upstream_fallback_key = f"{dep}.fallback_dir"
            if local_fallback_key in config:
                fallback_dir = Path(str(config[local_fallback_key]))
            elif upstream_fallback_key in config:
                fallback_dir = Path(str(config[upstream_fallback_key]))
            else:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {upstream_fallback_key}")

            logger.info(f"   🔄 Fallback Routing Activated for {dep}: Reading from {fallback_dir}")
            inputs_dict[dep] = fallback_dir

    return inputs_dict


def trigger_continuous_audits(config: Dict[str, Any], run_dir: Path, step_id: str, exported_files: List[Path]) -> None:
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