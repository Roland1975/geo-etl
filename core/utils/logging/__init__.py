# core/utils/logging/__init__.py

from core.utils.logging.cli_dag_audit_lines import (
    format_dag_routing_lines,
    setup_run_logger,
    write_execution_summary_txt,
)
from core.utils.logging.cli_doc_consolidator import (
    build_consolidated_yaml,
    get_latest_doc_version,
    resolve_current_build_id,
    resolve_ssot_dir,
)
from core.utils.logging.cli_log_formatters import (
    BRUSSELS_TZ,
    COLOR_BOLD_YELLOW,
    COLOR_CYAN,
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    COLOR_YELLOW,
    ColorConsoleFormatter,
    ExecutionCompactFilter,
    StripANSIFormatter,
    now_brussels,
)
from core.utils.logging.cli_step_banners import (
    display_global_execution_plan,
    log_step_context,
)
from core.utils.logging.crescendo_matrix_store import (
    build_default_crescendo_cells,
    reconcile_crescendo_matrix_from_runs,
    render_crescendo_markdown_report,
    upsert_crescendo_matrix_atomic,
)
from core.utils.logging.metrics_registry_prune import (
    prune_metrics_registry_to_disk_runs,
)
from core.utils.logging.metrics_registry_sink import (
    backfill_metrics_registry,
    extract_run_metrics_rows,
    record_run_metrics,
    upsert_metrics_registry_atomic,
)
from core.utils.logging.parquet_telemetry_sink import (
    ParquetRunEventHandler,
    append_heartbeat_row,
    flush_telemetry_parquets,
    init_telemetry_parquet_sink,
)

__all__ = [
    "BRUSSELS_TZ",
    "now_brussels",
    "COLOR_GREEN",
    "COLOR_RED",
    "COLOR_CYAN",
    "COLOR_YELLOW",
    "COLOR_BOLD_YELLOW",
    "COLOR_RESET",
    "ColorConsoleFormatter",
    "StripANSIFormatter",
    "ExecutionCompactFilter",
    "ParquetRunEventHandler",
    "append_heartbeat_row",
    "flush_telemetry_parquets",
    "init_telemetry_parquet_sink",
    "setup_run_logger",
    "get_latest_doc_version",
    "resolve_current_build_id",
    "resolve_ssot_dir",
    "build_consolidated_yaml",
    "format_dag_routing_lines",
    "display_global_execution_plan",
    "log_step_context",
    "backfill_metrics_registry",
    "build_default_crescendo_cells",
    "extract_run_metrics_rows",
    "prune_metrics_registry_to_disk_runs",
    "reconcile_crescendo_matrix_from_runs",
    "record_run_metrics",
    "render_crescendo_markdown_report",
    "upsert_crescendo_matrix_atomic",
    "upsert_metrics_registry_atomic",
    "write_execution_summary_txt",
]
