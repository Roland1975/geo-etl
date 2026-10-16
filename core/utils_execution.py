# core/utils_execution.py
# VERSION ID: 21
"""
[GLOBAL-ARC-31] Code Deduplication & Token Optimization.
Facade re-exporting execution and telemetry utilities from their canonical modules.
"""
from steps.utils_execution import (
    _ensure_telemetry_daemon,
    get_docker_stats,
    get_system_cpu,
    format_dual_docker_telemetry,
    log_perf,
    execute_concurrent_batch,
    get_max_threads,
    get_stage_dir_name,
    get_stage_run_dir,
    resolve_dependencies,
    trigger_continuous_audits
)

__all__ = [
    "_ensure_telemetry_daemon",
    "get_docker_stats",
    "get_system_cpu",
    "format_dual_docker_telemetry",
    "log_perf",
    "execute_concurrent_batch",
    "get_max_threads",
    "get_stage_dir_name",
    "get_stage_run_dir",
    "resolve_dependencies",
    "trigger_continuous_audits"
]