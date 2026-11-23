# core/utils/logging/cli_step_banners.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from core.utils.logging.cli_dag_audit_lines import format_dag_routing_lines
from core.utils.logging.cli_log_formatters import (
    COLOR_BOLD_YELLOW,
    COLOR_CYAN,
    COLOR_GREEN,
    COLOR_RESET,
    COLOR_YELLOW,
)


def display_global_execution_plan(
    main_logger: logging.Logger,
    run_id: str,
    run_dir: Path,
    config: Dict[str, Any],
    dag_name: Optional[str] = None,
) -> None:
    from core.utils.dag.dag_registry import get_dag_spec

    dag_spec = get_dag_spec(config, dag_name)
    active_dag = str(dag_spec["name"])
    exec_order = dag_spec["execution_order"]
    active_cnt = sum(
        1
        for entry in (exec_order if isinstance(exec_order, list) else [])
        if f"{(str(entry['id']) if isinstance(entry, dict) else str(entry))}.enabled" in config
        and bool(config[f"{(str(entry['id']) if isinstance(entry, dict) else str(entry))}.enabled"])
    )
    main_logger.info(
        f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL DAG DISPATCHER{COLOR_RESET} "
        f"| Run: {COLOR_CYAN}{run_id}{COLOR_RESET} | Active stages: {active_cnt}"
    )
    for line in format_dag_routing_lines(config, colorize=True, dag_name=active_dag):
        main_logger.info(line)


def log_step_context(
    main_logger: logging.Logger,
    dag_id: str,
    config: Dict[str, Any],
    run_dir: Path,
    inputs_dict: Dict[str, Path],
) -> None:
    main_logger.info(f"\n{COLOR_BOLD_YELLOW}Executing Stage: {dag_id.upper()}{COLOR_RESET}")
    for dep, path in inputs_dict.items():
        is_cur = run_dir in path.parents
        color = COLOR_GREEN if is_cur else COLOR_YELLOW
        mode_lbl = "CURRENT RUN" if is_cur else "FALLBACK DIR"
        main_logger.info(
            f"   🔗 Routing [{dep}]: {color}{mode_lbl}{COLOR_RESET} "
            f"-> {COLOR_CYAN}{path.as_posix()}{COLOR_RESET}"
        )
