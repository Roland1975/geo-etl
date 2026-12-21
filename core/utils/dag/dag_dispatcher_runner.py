# core/utils/dag/dag_dispatcher_runner.py

import importlib
import logging
from pathlib import Path
import time
from typing import Any, Dict, Mapping, Optional

from config.settings import resolve_ini_file_path
from core.telemetry_docker import (
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    init_telemetry_db,
)
from core.utils.dag.dag_dep_resolver import resolve_dependencies
from core.utils.dag.dag_registry import get_dag_spec, resolve_stage_dag
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.execution.exec_infra_locks import restart_valhalla_services
from core.utils.execution.exec_perf_logger import heartbeat_monitor
from core.utils.logging.cli_step_banners import log_step_context
from core.utils.logging.parquet_telemetry_sink import _HEARTBEAT_BUFFER, _TELEMETRY_LOCK


def execute_dag_stages(
    config: Dict[str, Any],
    run_dir: Path,
    main_logger: logging.Logger,
    dag_name: Optional[str] = None,
) -> None:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-27], [GLOBAL-ARC-35], [GLOBAL-ARC-46], [GLOBAL-ARC-52] & [REG-VAL-10] Iterates through the selected DAG's
    execution_order, resolves stage dependencies, and dispatches each active executor module.
    """
    dag_spec = get_dag_spec(config, dag_name)
    active_dag = str(dag_spec["name"])
    exec_order = dag_spec["execution_order"]

    init_telemetry_db(run_dir)
    ran_infra_isochrone = False
    for entry in exec_order:
        dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        enabled_key = f"{dag_id}.enabled"
        if enabled_key in config and bool(config[enabled_key]):
            if active_dag == "infra" and ran_infra_isochrone and dag_id == "infra_build_routing_pillars":
                engine_mode = str(config["engine.mode"]).strip().lower()
                skip_recreate = bool(config["infra_swap_and_healthcheck.skip_docker_recreate"])
                if engine_mode != "memory" and not skip_recreate:
                    main_logger.info(
                        "[REG-VAL-10] [OPS-VALHALLA-MEM] Auto-restarting Dual-Valhalla between INFRA isochrones (S40/S45) "
                        "and Stage 50 (infra_build_routing_pillars) to reclaim C++ RSS before 80-wave routing."
                    )
                    restart_valhalla_services(config, action="recreate", log=main_logger)
                else:
                    main_logger.info(
                        f"[REG-VAL-10] [OPS-VALHALLA-MEM] Skipping Dual-Valhalla auto-restart before infra_build_routing_pillars "
                        f"(engine.mode={engine_mode}, skip_docker_recreate={skip_recreate})."
                    )
            if f"{dag_id}.executor" in config:
                raw_exec = str(config[f"{dag_id}.executor"])
                executor_module = raw_exec if "." in raw_exec else f"executors.{raw_exec}"
            else:
                executor_module = f"executors.exec_{dag_id}"

            stage_title = dag_id
            stg_dir_name = get_stage_dir_name(config, dag_id, dag_name=active_dag)
            t0_stg = time.time()
            main_logger.info(f"▶ [{stg_dir_name}] START")
            inputs_dict = resolve_dependencies(config, run_dir, dag_id, dag_name=active_dag)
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
                stg_rows = [r for r in _HEARTBEAT_BUFFER if ("stage_id" in r and str(r["stage_id"]) == dag_id)]
            dur_s = time.time() - t0_stg
            peak_etl = max((float(r["etl_ram_mb"]) for r in stg_rows), default=0.0)
            peak_v1 = max((float(r["valhalla1_ram_mb"]) for r in stg_rows), default=0.0)
            peak_v2 = max((float(r["valhalla2_ram_mb"]) for r in stg_rows), default=0.0)
            peak_spill = max((float(r["temp_spill_mb"]) for r in stg_rows), default=0.0)
            main_logger.info(
                f"✅ [{stg_dir_name}] DONE ({dur_s:.2f}s | geo-etl {peak_etl:.1f} MB | "
                f"valhalla {peak_v1:.1f} MB | valhalla-2 {peak_v2:.1f} MB | spill {peak_spill:.2f} MB)"
            )
            if active_dag == "infra" and dag_id in ("infra_build_isochrones_res9", "infra_build_transit_isochrones"):
                ran_infra_isochrone = True
        else:
            main_logger.info(f"⏭️  Skipping Inactive Stage: {dag_id.upper()}")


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
