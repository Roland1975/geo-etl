# main.py
# VERSION ID: 34

from datetime import datetime
import logging
from pathlib import Path
import sys
import time

from config.settings import CONFIG
from core.engine import ConnectionTracker, clean_temp_spill
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_dispatcher import execute_dag_stages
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


def main() -> None:
    start_time = time.time()
    release = str(CONFIG["ingest_overture_transit.overture_release"])
    dataset = str(CONFIG["ingest_overture_transit.overture_source_dataset"])
    toi = (
        str(CONFIG["global.active_toi"])
        if "global.active_toi" in CONFIG else str(CONFIG["global.toi_name"])
    )
    ts_str = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{ts_str}_{release}_{dataset}_{toi}"
    base_dir = (
        Path(str(CONFIG["global.output_base_dir"]))
        if "global.output_base_dir" in CONFIG else Path("data/runs")
    )
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    setup_run_logger(run_dir)
    latest_version = get_latest_doc_version()
    freeze_run_artifacts(run_dir, CONFIG, version=latest_version)
    display_global_execution_plan(main_logger, run_id, run_dir, CONFIG)

    try:
        execute_dag_stages(CONFIG, run_dir, main_logger)
        clean_temp_spill(CONFIG)
        main_logger.info("")
        elapsed = time.time() - start_time
        telemetry = format_dual_docker_telemetry()
        main_logger.info(
            f"🎉 {COLOR_GREEN}ETL DAG PIPELINE FINISHED{COLOR_RESET} "
            f"(Time: {elapsed:.2f}s) [\033[96m{telemetry}\033[0m]"
        )
    except Exception as e:
        clean_temp_spill(CONFIG)
        main_logger.error("")
        elapsed = time.time() - start_time
        telemetry = format_dual_docker_telemetry()
        main_logger.error(
            f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} "
            f"(Time: {elapsed:.2f}s) [\033[96m{telemetry}\033[0m]"
        )
        main_logger.error(f"Reason: {str(e)}")
        if isinstance(e, ValueError):
            raise ValueError(f"[GLOBAL-ARC-27] {e}") from e
        raise RuntimeError(f"[GLOBAL-ARC-27] ETL pipeline aborted critically: {e}") from e
    finally:
        ConnectionTracker().audit_connections()


if __name__ == "__main__":
    main()