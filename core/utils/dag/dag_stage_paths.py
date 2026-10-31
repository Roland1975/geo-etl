# core/utils/dag/dag_stage_paths.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, Optional


def get_stage_dir_name(config: Optional[Dict[str, Any]], dag_id: str) -> str:
    """
    [REG-GEN-SRC-01] Resolves the run subdirectory name prefixed with its 2-digit DAG display index[cite: 1].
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
    [REG-GEN-SRC-01] Returns the stage directory path inside run_dir (<run_dir>/<idx:02d>_<id>)[cite: 1].
    """
    return run_dir / get_stage_dir_name(config, dag_id)