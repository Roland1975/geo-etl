# core/utils/dag/dag_stage_paths.py

from pathlib import Path
from typing import Any, List, Mapping, Optional

from config.settings import resolve_ini_file_path
from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags, resolve_stage_dag
from core.utils.execution.exec_overture_locks import resolve_active_overture_release


def get_stage_dir_name(
    config: Optional[Mapping[str, Any]], dag_id: str, dag_name: Optional[str] = None
) -> str:
    """
    [REG-GEN-SRC-01] & [GLOBAL-ARC-52] Resolves the run subdirectory name prefixed with its 2-digit DAG display index.
    """
    if config is None:
        return dag_id
    orders: List[Any] = []
    if dag_name is not None:
        orders = [get_dag_spec(config, dag_name)["execution_order"]]
    elif "dags.registry" in config:
        orders = [get_dag_spec(config, d)["execution_order"] for d in list_registered_dags(config)]
    elif "dag.execution_order" in config:
        orders = [config["dag.execution_order"]]
    for exec_order in orders:
        if isinstance(exec_order, list):
            for entry in exec_order:
                if isinstance(entry, dict) and "id" in entry and "idx" in entry:
                    if str(entry["id"]) == dag_id:
                        return f"{int(entry['idx']):02d}_{dag_id}"
    return dag_id


def get_stage_run_dir(
    config: Optional[Mapping[str, Any]], run_dir: Path, dag_id: str, dag_name: Optional[str] = None
) -> Path:
    """
    [REG-GEN-SRC-01] & [GLOBAL-ARC-52] Returns the stage directory path inside run_dir (<run_dir>/<idx:02d>_<id>).
    """
    return run_dir / get_stage_dir_name(config, dag_id, dag_name=dag_name)


def resolve_stage_ini_path(
    config: Optional[Mapping[str, Any]],
    stage_id: str,
    ini_dir: Optional[Path] = None,
) -> Path:
    """
    [GLOBAL-ARC-52] & [GLOBAL-CFG-1] Resolves the INI file path for stage_id with DAG prefix and legacy fallback.
    """
    target_dir = ini_dir if ini_dir is not None else Path("config/ini")
    dag_name: Optional[str] = None
    if config is not None and ("dags.registry" in config or "dag.execution_order" in config):
        dag_name = resolve_stage_dag(config, stage_id)
    return resolve_ini_file_path(target_dir, stage_id, dag_name=dag_name)


def resolve_overture_derived_divisions_dir(
    config: Optional[Mapping[str, Any]], root_dir: Path
) -> Optional[Path]:
    """
    [GLOBAL-ARC-31] & [REG-DL-03] Resolves the existing Overture derived/divisions directory if configured and present.
    """
    if (
        config is None
        or "global.overture_base_dir" not in config
        or ("global.overture_source_dataset" not in config and "ingest_overture_transit.overture_source_dataset" not in config)
    ):
        return None
    ov_base_raw = str(config["global.overture_base_dir"]).strip().strip('"').strip("'")
    ov_base_cand = root_dir / ov_base_raw
    ov_base = ov_base_cand if ov_base_cand.is_dir() else Path(ov_base_raw)
    if not ov_base.is_dir():
        return None
    ds_key = "global.overture_source_dataset" if "global.overture_source_dataset" in config else "ingest_overture_transit.overture_source_dataset"
    ds_name = str(config[ds_key]).strip().strip('"').strip("'")
    try:
        rel_name = resolve_active_overture_release(config)
    except (FileNotFoundError, KeyError, ValueError):
        return None
    if not rel_name or not ds_name:
        return None
    derived_div_dir = ov_base / rel_name / ds_name / "derived" / "divisions"
    return derived_div_dir if derived_div_dir.is_dir() else None