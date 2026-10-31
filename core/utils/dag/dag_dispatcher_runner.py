# core/utils/dag/dag_dispatcher_runner.py
# VERSION ID: 01

import importlib
import logging
from pathlib import Path
from typing import Any, Dict

from core.telemetry_docker import format_dual_docker_telemetry
from core.utils.dag.dag_dep_resolver import resolve_dependencies
from core.utils.logging.cli_step_banners import log_step_context


def execute_dag_stages(
    config: Dict[str, Any], run_dir: Path, main_logger: logging.Logger
) -> None:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-27] & [GLOBAL-ARC-35] Iterates through dag.execution_order,
    resolves stage dependencies, and dispatches each active executor module[cite: 1].
    """
    if "dag.execution_order" not in config:
        raise KeyError(
            "[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order'."
        )

    for entry in config["dag.execution_order"]:
        dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        enabled_key = f"{dag_id}.enabled"
        if enabled_key in config and bool(config[enabled_key]):
            if f"{dag_id}.executor" in config:
                raw_exec = str(config[f"{dag_id}.executor"])
                executor_module = raw_exec if "." in raw_exec else f"executors.{raw_exec}"
            else:
                executor_module = f"executors.exec_{dag_id}"

            inputs_dict = resolve_dependencies(config, run_dir, dag_id)
            log_step_context(main_logger, dag_id, config, run_dir, inputs_dict)

            try:
                module = importlib.import_module(executor_module)
            except ImportError as e:
                raise ImportError(
                    f"[GLOBAL-ARC-27] Failed to load executor module '{executor_module}': {e}"
                ) from e

            if hasattr(module, "run"):
                module.run(config, run_dir, dag_id, inputs_dict)
            elif hasattr(module, f"run_{dag_id}"):
                getattr(module, f"run_{dag_id}")(config, run_dir)
            else:
                raise AttributeError(
                    f"[GLOBAL-ARC-27] Executor {executor_module} lacks 'run' method."
                )

            telemetry = format_dual_docker_telemetry()
            main_logger.info(f"   ✅ Stage '{dag_id}' completed. [\033[96m{telemetry}\033[0m]")
        else:
            main_logger.info(f"⏭️  Skipping Inactive Stage: {dag_id.upper()}")