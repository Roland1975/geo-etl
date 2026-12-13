# main.py

import argparse
from contextlib import nullcontext
from datetime import datetime
import logging
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional

from config.settings import CONFIG, load_config
from core.engine import ConnectionTracker, clean_temp_spill
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_config import verify_active_footprint_preflight
from core.utils.utils_dag_dispatcher import execute_dag_stages
from core.utils.utils_dag_routing import (
    get_dag_run_dir,
    get_dag_spec,
    infra_read_lock,
    overture_read_lock,
    verify_exports_preflight,
    verify_infra_preflight,
    verify_lineage_pinning,
    verify_overture_preflight,
)
from core.utils.utils_execution import (
    resolve_active_overture_release,
    resolve_dependencies,
)
from core.utils.utils_logging_cli import (
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    ColorConsoleFormatter,
    StripANSIFormatter,
    build_consolidated_yaml,
    display_global_execution_plan,
    flush_telemetry_parquets,
    format_dag_routing_lines,
    get_latest_doc_version,
    log_step_context,
    record_run_metrics,
    resolve_current_build_id,
    resolve_ssot_dir,
    setup_run_logger,
    write_execution_summary_txt,
)
from core.utils.utils_time_capsule import freeze_run_artifacts
from tools.datalake_cockpit import DatalakeCockpitTool
from tools.export_infra_maps import export_infra_maps
from tools.reproduce_script import ReproduceScriptTool

__all__ = [
    "ColorConsoleFormatter",
    "StripANSIFormatter",
    "setup_run_logger",
    "get_latest_doc_version",
    "resolve_current_build_id",
    "resolve_ssot_dir",
    "build_consolidated_yaml",
    "format_dag_routing_lines",
    "ParquetContractValidator",
    "freeze_run_artifacts",
    "resolve_dependencies",
    "log_step_context",
    "main",
]

logger = logging.getLogger()
logger.setLevel(logging.INFO)
for handler in logger.handlers[:]:
    logger.removeHandler(handler)

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(ColorConsoleFormatter())
logger.addHandler(console_handler)

main_logger = logging.getLogger("main")


def main(dag_name: Optional[str] = None, config: Optional[Dict[str, Any]] = None) -> None:
    """[GLOBAL-ARC-35], [GLOBAL-ARC-52], [TOOL-DEVEX-12] & [TOOL-DEVEX-13] Multi-DAG pipeline entrypoint forging dynamic Time Capsule run IDs."""
    start_time = time.time()
    active_cfg: Dict[str, Any] = (
        config if config is not None else (load_config(dag_name=dag_name) if dag_name is not None else CONFIG)
    )
    dag_spec = get_dag_spec(active_cfg, dag_name)
    active_dag = str(dag_spec["name"])
    prefix = str(dag_spec["prefix"])
    field_vals: List[str] = []
    for fkey in dag_spec["run_id_fields"]:
        if fkey == "global.active_toi":
            val = (
                str(active_cfg["global.active_toi"])
                if "global.active_toi" in active_cfg
                else str(active_cfg["global.toi_name"])
            )
        elif fkey == "global.overture_release":
            val = resolve_active_overture_release(active_cfg)
        else:
            val = str(active_cfg[fkey])
        field_vals.append(val)
    ts_str = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = "_".join([prefix, ts_str] + field_vals)
    base_dir = Path(str(active_cfg["global.output_base_dir"]).strip().strip('"').strip("'"))
    run_dir = get_dag_run_dir(active_cfg, active_dag, run_id, runs_base_dir=base_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    setup_run_logger(run_dir)
    latest_version = get_latest_doc_version()
    current_build_id = resolve_current_build_id()
    freeze_run_artifacts(
        run_dir, active_cfg, version=latest_version, dag_name=active_dag, build_id=current_build_id
    )
    display_global_execution_plan(main_logger, run_id, run_dir, active_cfg, dag_name=active_dag)

    active_stages: List[str] = []
    for entry in dag_spec["execution_order"]:
        stage_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        enabled_key = f"{stage_id}.enabled"
        if enabled_key in active_cfg and bool(active_cfg[enabled_key]):
            active_stages.append(stage_id)

    run_status = "FAILED"
    run_error_reason: Optional[str] = None
    try:
        requires_infra = bool(dag_spec["requires_infra_preflight"])
        requires_overture = bool(dag_spec["requires_overture_preflight"])
        requires_iso_parent = bool(dag_spec["requires_iso_parent_preflight"])
        infra_lock_ctx: Any = infra_read_lock(active_cfg) if requires_infra else nullcontext()
        overture_lock_ctx: Any = overture_read_lock(active_cfg) if requires_overture else nullcontext()
        with infra_lock_ctx:
            with overture_lock_ctx:
                if bool(dag_spec["requires_footprint_preflight"]) and "global.perimeters_toi_cfg_csv" in active_cfg and "global.active_toi" in active_cfg and str(active_cfg["global.active_toi"]).strip() != "test_toi":
                    verify_active_footprint_preflight(active_cfg, toi_slug=str(active_cfg["global.active_toi"]))
                if requires_infra:
                    verify_infra_preflight(active_cfg, active_stages)
                if requires_overture:
                    verify_overture_preflight(active_cfg, active_stages)
                if requires_iso_parent:
                    verify_exports_preflight(active_cfg, active_stages)
                verify_lineage_pinning(active_cfg, active_stages)
                execute_dag_stages(active_cfg, run_dir, main_logger, dag_name=active_dag)
        if (
            active_dag == "iso"
            and "global.infra_maps_dir" in active_cfg
            and "global.active_toi" in active_cfg
            and str(active_cfg["global.active_toi"]).strip() != "test_toi"
            and not (
                base_dir.is_absolute()
                and not Path(str(active_cfg["global.infra_maps_dir"]).strip().strip('"').strip("'")).is_absolute()
            )
        ):
            maps_res = export_infra_maps(active_cfg)
            main_logger.info(
                f"[TOOL-DEVEX-02] Refreshed 4 infra diagnostic GeoJSON maps in {maps_res['maps_dir'].as_posix()}."
            )
        main_logger.info("")
        elapsed = time.time() - start_time
        main_logger.info(
            f"🎉 {COLOR_GREEN}ETL DAG PIPELINE FINISHED{COLOR_RESET} (Time: {elapsed:.2f}s)"
        )
        run_status = "SUCCESS"
    except Exception as e:
        run_error_reason = str(e)
        main_logger.error("")
        elapsed = time.time() - start_time
        main_logger.error(
            f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} (Time: {elapsed:.2f}s)"
        )
        main_logger.error(f"Reason: {str(e)}")
        if isinstance(e, FileNotFoundError):
            raise FileNotFoundError(f"[GLOBAL-ARC-27] {e}") from e
        if isinstance(e, ValueError):
            raise ValueError(f"[GLOBAL-ARC-27] {e}") from e
        raise RuntimeError(f"[GLOBAL-ARC-27] ETL pipeline aborted critically: {e}") from e
    finally:
        if (
            "global.metrics_dir" in active_cfg
            and str(active_cfg["global.metrics_dir"]).strip().strip('"').strip("'")
            and not (
                base_dir.is_absolute()
                and not Path(str(active_cfg["global.metrics_dir"]).strip().strip('"').strip("'")).is_absolute()
            )
        ):
            try:
                flush_telemetry_parquets(run_dir, force=True)
                record_run_metrics(run_dir, active_cfg, status=run_status)
            except (OSError, ValueError, KeyError, RuntimeError) as metrics_exc:
                main_logger.warning(f"[GLOBAL-ARC-46] Non-blocking metrics registry hook failed: {metrics_exc}")
        try:
            flush_telemetry_parquets(run_dir, force=True)
            write_execution_summary_txt(
                run_dir,
                active_cfg,
                status=run_status,
                wall_duration_s=time.time() - start_time,
                dag_name=active_dag,
                error_reason=run_error_reason,
            )
        except (OSError, ValueError, KeyError, RuntimeError) as summary_exc:
            main_logger.warning(f"[GLOBAL-ARC-46] Non-blocking execution summary hook failed: {summary_exc}")
        active_toi_val = str(active_cfg["global.active_toi"]).strip() if "global.active_toi" in active_cfg else ""
        if not base_dir.is_absolute() and active_toi_val != "test_toi":
            hook_root = Path.cwd()
            try:
                repro_t0 = time.perf_counter()
                repro_out = hook_root / run_dir / "reproduce_e2e.sh"
                ReproduceScriptTool(root_dir=hook_root, config=active_cfg).execute(
                    run_id=run_id, dag_name=active_dag, out_path=repro_out,
                )
                main_logger.info(
                    f"[TOOL-DEVEX-13] Post-run reproduce_e2e.sh generated in {time.perf_counter() - repro_t0:.2f}s"
                    f" ({(run_dir / 'reproduce_e2e.sh').as_posix()})."
                )
            except (OSError, ValueError, KeyError, RuntimeError) as repro_exc:
                main_logger.warning(f"[TOOL-DEVEX-13] Non-blocking reproduce_e2e.sh post-run hook failed: {repro_exc}")
            try:
                cockpit_t0 = time.perf_counter()
                cockpit_tool = DatalakeCockpitTool(root_dir=hook_root, config=active_cfg)
                cockpit_index = cockpit_tool.build_index(include_archive=True)
                cockpit_tool.render_html_portal(
                    cockpit_index,
                    hook_root / run_dir / "reports" / "cockpit",
                    snapshot_run=run_id,
                )
                portal_out = cockpit_tool.resolve_default_out_dir()
                cockpit_tool.render_html_portal(cockpit_index, portal_out)
                portal_rel = (
                    portal_out.relative_to(hook_root).as_posix()
                    if portal_out.is_relative_to(hook_root)
                    else portal_out.as_posix()
                )
                main_logger.info(
                    f"[TOOL-DEVEX-12] Post-run cockpit refreshed in {time.perf_counter() - cockpit_t0:.2f}s"
                    f" (snapshot={(run_dir / 'reports' / 'cockpit' / 'index.html').as_posix()}, portal={portal_rel}/index.html)."
                )
            except (OSError, ValueError, KeyError, RuntimeError) as cockpit_exc:
                main_logger.warning(f"[TOOL-DEVEX-12] Non-blocking cockpit post-run hook failed: {cockpit_exc}")
        try:
            clean_temp_spill(active_cfg)
        finally:
            ConnectionTracker().audit_connections()


if __name__ == "__main__":
    cli_parser = argparse.ArgumentParser(description="GEO ETL Multi-DAG Pipeline Dispatcher")
    cli_parser.add_argument("--dag", type=str, default=None)
    cli_args = cli_parser.parse_args()
    main(dag_name=cli_args.dag, config=load_config(dag_name=cli_args.dag))