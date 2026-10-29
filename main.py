# main.py
# VERSION ID: 32

from datetime import datetime
import importlib
import logging
from pathlib import Path
import sys
import time

from config.settings import CONFIG
from core.engine import ConnectionTracker, clean_temp_spill
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, resolve_dependencies
from core.utils.utils_logging_cli import (
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    ColorConsoleFormatter,
    StripANSIFormatter,
    build_consolidated_yaml,
    display_global_execution_plan,
    format_dag_routing_lines,
    get_latest_doc_version,
    log_step_context,
    setup_run_logger,
)
from core.utils.utils_time_capsule import _generate_docs, freeze_run_artifacts

__all__ = [
    "ColorConsoleFormatter",
    "StripANSIFormatter",
    "setup_run_logger",
    "get_latest_doc_version",
    "build_consolidated_yaml",
    "format_dag_routing_lines",
    "ParquetContractValidator",
    "_generate_docs",
    "freeze_run_artifacts",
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


def main() -> None:
    start_time = time.time()
    release = str(CONFIG["ingest_overture_transit.overture_release"])
    dataset = str(CONFIG["ingest_overture_transit.overture_source_dataset"])
    toi = str(CONFIG["global.active_toi"]) if "global.active_toi" in CONFIG else str(CONFIG["global.toi_name"])
    run_id = f"ISO_{datetime.now().strftime('%Y%m%dT%H%M%S')}_{release}_{dataset}_{toi}"
    base_dir = Path(str(CONFIG["global.output_base_dir"])) if "global.output_base_dir" in CONFIG else Path("data/runs")
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    setup_run_logger(run_dir)
    latest_version = get_latest_doc_version()
    freeze_run_artifacts(run_dir, CONFIG, version=latest_version)
    display_global_execution_plan(main_logger, run_id, run_dir, CONFIG)

    try:
        if "dag.execution_order" not in CONFIG:
            raise KeyError("[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration.")

        for entry in CONFIG["dag.execution_order"]:
            dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            enabled_key = f"{dag_id}.enabled"
            if enabled_key in CONFIG and bool(CONFIG[enabled_key]):
                if f"{dag_id}.executor" in CONFIG:
                    raw_exec = str(CONFIG[f"{dag_id}.executor"])
                    executor_module = raw_exec if "." in raw_exec else f"executors.{raw_exec}"
                else:
                    executor_module = f"executors.exec_{dag_id}"

                inputs_dict = resolve_dependencies(CONFIG, run_dir, dag_id)
                log_step_context(main_logger, dag_id, CONFIG, run_dir, inputs_dict)

                try:
                    module = importlib.import_module(executor_module)
                except ImportError as e:
                    raise ImportError(f"[GLOBAL-ARC-27] Failed to load dynamically executor module '{executor_module}': {e}")

                if hasattr(module, "run"):
                    module.run(CONFIG, run_dir, dag_id, inputs_dict)
                elif hasattr(module, f"run_{dag_id}"):
                    getattr(module, f"run_{dag_id}")(CONFIG, run_dir)
                else:
                    raise AttributeError(
                        f"[GLOBAL-ARC-27] Executor {executor_module} lacks standard 'run' or 'run_{dag_id}' method."
                    )

                main_logger.info(f"   ✅ Stage '{dag_id}' completed. [\033[96m{format_dual_docker_telemetry()}\033[0m]")
            else:
                main_logger.info(f"⏭️  Skipping Inactive Stage: {dag_id.upper()}")

        clean_temp_spill(CONFIG)
        main_logger.info("")
        main_logger.info(
            f"🎉 {COLOR_GREEN}ETL DAG PIPELINE FINISHED{COLOR_RESET} "
            f"(Time: {time.time() - start_time:.2f}s) [\033[96m{format_dual_docker_telemetry()}\033[0m]"
        )
    except Exception as e:
        clean_temp_spill(CONFIG)
        main_logger.error("")
        main_logger.error(
            f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} "
            f"(Time: {time.time() - start_time:.2f}s) [\033[96m{format_dual_docker_telemetry()}\033[0m]"
        )
        main_logger.error(f"Reason: {str(e)}")
        raise e
    finally:
        ConnectionTracker().audit_connections()


if __name__ == "__main__":
    main()