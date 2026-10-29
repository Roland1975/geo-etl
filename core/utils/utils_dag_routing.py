# core/utils/utils_dag_routing.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def get_stage_dir_name(config: Optional[Dict[str, Any]], dag_id: str) -> str:
    """
    [REG-GEN-SRC-01] Resolves the run subdirectory name prefixed with its 2-digit DAG display index
    (e.g., '40_compute_metrics'), falling back to 'dag_id' if not declared in dag.execution_order.
    """
    if config is not None and "dag.execution_order" in config:
        exec_order = config["dag.execution_order"]
        if isinstance(exec_order, list):
            for entry in exec_order:
                if isinstance(entry, dict) and "id" in entry and "idx" in entry:
                    if str(entry["id"]) == dag_id:
                        return f"{int(entry['idx']):02d}_{dag_id}"
    return dag_id


def get_stage_run_dir(config: Optional[Dict[str, Any]], run_dir: Path, dag_id: str) -> Path:
    """
    [REG-GEN-SRC-01] Returns the stage directory path inside run_dir (<run_dir>/<idx:02d>_<id>).
    """
    return run_dir / get_stage_dir_name(config, dag_id)


def resolve_dependencies(config: Dict[str, Any], run_dir: Path, dag_id: str) -> Dict[str, Path]:
    """
    [REG-GEN-SRC-01] Resolves DAG input directories per primary key 'dag_id'.
    Supports prefixed current-run stage directories (<idx:02d>_<dep>) as well as fallback overrides
    (fallback_<dep>_run_id, fallback_<dep>_dir, or <dep>.fallback_dir).
    """
    inputs_dict: Dict[str, Path] = {}
    depends_on_key = f"{dag_id}.depends_on"
    if depends_on_key not in config:
        return inputs_dict

    dependencies = config[depends_on_key]
    if not isinstance(dependencies, list):
        raise TypeError(f"[GLOBAL-ARC-25] '{depends_on_key}' must be a strictly evaluated list.")

    for dep in dependencies:
        routing_key = f"{dag_id}.load_{dep}_current_run"
        try:
            use_current = bool(config[routing_key])
        except KeyError:
            raise KeyError(f"[GLOBAL-ARC-25] Missing routing strategy key: {routing_key}")

        if use_current:
            inputs_dict[dep] = get_stage_run_dir(config, run_dir, dep)
        else:
            local_run_id_key = f"{dag_id}.fallback_{dep}_run_id"
            local_fallback_key = f"{dag_id}.fallback_{dep}_dir"
            upstream_fallback_key = f"{dep}.fallback_dir"

            if local_run_id_key in config and str(config[local_run_id_key]).strip():
                raw_run_id = str(config[local_run_id_key]).strip()
                raw_path = Path(raw_run_id)
                if raw_path.exists():
                    fallback_dir = raw_path
                else:
                    base_runs_dir = (
                        Path(str(config["global.output_base_dir"]))
                        if "global.output_base_dir" in config
                        else run_dir.parent
                    )
                    cand_prefixed = get_stage_run_dir(config, base_runs_dir / raw_run_id, dep)
                    fallback_dir = cand_prefixed if cand_prefixed.exists() else (base_runs_dir / raw_run_id / dep)
            elif local_fallback_key in config:
                fallback_dir = Path(str(config[local_fallback_key]))
            elif upstream_fallback_key in config:
                fallback_dir = Path(str(config[upstream_fallback_key]))
            else:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {upstream_fallback_key}")

            logger.info(f"   🔄 Fallback Routing Activated for {dep}: Reading from {fallback_dir}")
            inputs_dict[dep] = fallback_dir

    return inputs_dict


def trigger_continuous_audits(config: Dict[str, Any], run_dir: Path, dag_id: str, exported_files: List[Path]) -> None:
    """
    [TOOL-AUDIT-00] Continuous Ultra-Light TXT Audit.
    YAML and HTML QA artifacts have been decoupled to the standalone geo-etl-qa repository.
    """
    if not exported_files:
        return

    from core.audit.utils_audit_txt import generate_txt_audit_step
    from core.engine import get_duckdb_connection

    base_dir = (
        run_dir.parents[2]
        if (
            run_dir.is_absolute()
            and len(run_dir.parents) >= 3
            and run_dir.parent.name == "runs"
            and run_dir.parent.parent.name == "data"
        )
        else Path(".")
    )

    conn_audit = get_duckdb_connection(config, context_id=f"audit_{dag_id}")
    try:
        audit_path = generate_txt_audit_step(
            run_dir.name, base_dir, conn_audit, exported_files, dag_id=dag_id, config=config
        )
        logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
    finally:
        conn_audit.close()