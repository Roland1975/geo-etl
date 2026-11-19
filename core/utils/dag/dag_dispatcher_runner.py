# core/utils/dag/dag_dispatcher_runner.py
# VERSION ID: 04

import importlib
import logging
from pathlib import Path
import time
from typing import Any, Dict

from core.telemetry_docker import (
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    init_telemetry_db,
)
from core.utils.dag.dag_dep_resolver import resolve_dependencies
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.execution.exec_perf_logger import heartbeat_monitor
from core.utils.logging.cli_step_banners import log_step_context
from core.utils.logging.parquet_telemetry_sink import _HEARTBEAT_BUFFER, _TELEMETRY_LOCK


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

    init_telemetry_db(run_dir)
    for entry in config["dag.execution_order"]:
        dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        enabled_key = f"{dag_id}.enabled"
        if enabled_key in config and bool(config[enabled_key]):
            if f"{dag_id}.executor" in config:
                raw_exec = str(config[f"{dag_id}.executor"])
                executor_module = raw_exec if "." in raw_exec else f"executors.{raw_exec}"
            else:
                executor_module = f"executors.exec_{dag_id}"

            stage_title = (
                str(config[f"{dag_id}.title"])
                if f"{dag_id}.title" in config
                else dag_id
            )
            stg_dir_name = get_stage_dir_name(config, dag_id)
            t0_stg = time.time()
            main_logger.info(f"▶ [{stg_dir_name}] START")
            inputs_dict = resolve_dependencies(config, run_dir, dag_id)
            log_step_context(main_logger, dag_id, config, run_dir, inputs_dict)
            main_logger.info(format_stage_initial_telemetry(dag_id, stage_title, run_dir=run_dir))

            try:
                module = importlib.import_module(executor_module)
            except ImportError as e:
                raise ImportError(
                    f"[GLOBAL-ARC-27] Failed to load executor module '{executor_module}': {e}"
                ) from e

            with heartbeat_monitor(stage_title, dag_id, run_dir=run_dir):
                if hasattr(module, "run"):
                    module.run(config, run_dir, dag_id, inputs_dict)
                elif hasattr(module, f"run_{dag_id}"):
                    getattr(module, f"run_{dag_id}")(config, run_dir)
                else:
                    raise AttributeError(
                        f"[GLOBAL-ARC-27] Executor {executor_module} lacks 'run' method."
                    )

            main_logger.info(format_stage_summary_telemetry(dag_id, stage_title, run_dir=run_dir))
            with _TELEMETRY_LOCK:
                stg_rows = [r for r in _HEARTBEAT_BUFFER if str(r.get("stage_id")) == dag_id]
            dur_s = time.time() - t0_stg
            peak_ram = max((float(r["etl_ram_mb"]) for r in stg_rows), default=0.0)
            v_avg = (
                sum((float(r["valhalla1_cpu_pct"]) + float(r["valhalla2_cpu_pct"])) * 0.5 for r in stg_rows)
                / max(1, len(stg_rows))
            )
            main_logger.info(
                f"✅ [{stg_dir_name}] DONE ({dur_s:.2f}s | geo-etl peak {peak_ram:.1f} MB | v1/v2 avg {v_avg:.1f}%)"
            )
        else:
            main_logger.info(f"⏭️  Skipping Inactive Stage: {dag_id.upper()}")
