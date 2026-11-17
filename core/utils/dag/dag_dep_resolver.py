# core/utils/dag/dag_dep_resolver.py
# VERSION ID: 02

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.utils.dag.dag_stage_paths import get_stage_run_dir

logger = logging.getLogger(__name__)


def resolve_dependencies(config: Dict[str, Any], run_dir: Path, dag_id: str) -> Dict[str, Path]:
    """
    [REG-GEN-SRC-01] Resolves DAG input directories per primary key 'dag_id'[cite: 1].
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
        except KeyError as e:
            raise KeyError(f"[GLOBAL-ARC-25] Missing routing strategy key: {routing_key}") from e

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
                    fallback_dir = (
                        cand_prefixed if cand_prefixed.exists() else (base_runs_dir / raw_run_id / dep)
                    )
            elif local_fallback_key in config:
                fallback_dir = Path(str(config[local_fallback_key]))
            elif upstream_fallback_key in config:
                fallback_dir = Path(str(config[upstream_fallback_key]))
            else:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {upstream_fallback_key}")

            logger.info(f"   🔄 Fallback Routing Activated for {dep}: Reading from {fallback_dir}")
            inputs_dict[dep] = fallback_dir

    return inputs_dict


def trigger_continuous_audits(
    config: Dict[str, Any], run_dir: Path, dag_id: str, exported_files: List[Path]
) -> None:
    """
    [GLOBAL-ARC-34] & [TOOL-AUDIT-00] Continuous Ultra-Light TXT Audit[cite: 1].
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