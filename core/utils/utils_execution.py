# core/utils/utils_execution.py
# VERSION ID: 05

from core.telemetry_docker import (
    _ensure_telemetry_daemon,
    format_dual_docker_telemetry,
    get_docker_stats,
    get_system_cpu,
)
from core.utils.dag.dag_dep_resolver import (
    resolve_dependencies,
    trigger_continuous_audits,
)
from core.utils.dag.dag_stage_paths import get_stage_dir_name, get_stage_run_dir
from core.utils.execution.exec_batch_runner import execute_concurrent_batch
from core.utils.execution.exec_perf_logger import get_max_threads, log_perf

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
    "trigger_continuous_audits",
]