# tests/test_GLOBAL_ARC_40_44_scale_up.py
# VERSION ID: 06
import pytest
import re
from pathlib import Path


def test_GLOBAL_ARC_40_no_manual_garbage_collection() -> None:
    """
    [GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection.
    """
    forbidden_pattern = re.compile(r'gc\.collect\(\)')

    directories = [Path("core"), Path("executors")]
    for directory in directories:
        if not directory.exists():
            continue
        for py_file in directory.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
            if forbidden_pattern.search(clean_content):
                pytest.fail(
                    f"[GLOBAL-ARC-40] Architecture Violation: Manual gc.collect() found in {py_file.name}. "
                    f"Rely on lexical scoping instead."
                )


def test_GLOBAL_ARC_42_and_48_concurrency_executors_enforcement() -> None:
    """
    [GLOBAL-ARC-42] Anti-MVCC Map-Reduce Zero-MVCC Architecture (ThreadPoolExecutor on I/O & SQL Map).
    [GLOBAL-ARC-48] GIL Destruction via ProcessPoolExecutor on CPU-bound geometry stages (Alias 26 & Alias 27).
    """
    thread_pool_files = [
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_30_compute_metrics.py")
    ]
    process_pool_files = [
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py")
    ]

    for logic_file in thread_pool_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        content = logic_file.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
        assert "concurrent.futures.ThreadPoolExecutor" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must use ThreadPoolExecutor."
        )
        assert "._process_chunk" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must isolate logic in `_process_chunk`."
        )

    for logic_file in process_pool_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        content = logic_file.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
        assert "concurrent.futures.ProcessPoolExecutor" in clean_content, (
            f"[GLOBAL-ARC-48] {logic_file.name} must use ProcessPoolExecutor to bypass the Python GIL."
        )
        assert "._process_chunk" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must isolate logic in `_process_chunk`."
        )


def test_GLOBAL_ARC_44_zero_ram_reduce_view() -> None:
    """
    [GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW.
    """
    target_files = [
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py"),
        Path("core/logic_32_assemble_metrics.py")
    ]
    for logic_file in target_files:
        if not logic_file.exists():
            continue

        content = logic_file.read_text(encoding="utf-8")
        forbidden_sql_regex = "CREA" + "TE" + r"\s+" + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet"

        match = re.search(forbidden_sql_regex, content, re.IGNORECASE)
        if match:
            pytest.fail(
                f"[GLOBAL-ARC-44] Architecture Violation: Found physical materialized table in {logic_file.name}. "
                f"You MUST use a virtual view for zero-RAM streaming."
            )

        expected_sql_regex = r'CREATE\s+(OR\s+REPLACE\s+TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT'
        assert re.search(expected_sql_regex, content, re.IGNORECASE) is not None, (
            f"[GLOBAL-ARC-44] Architecture Violation: {logic_file.name} processor must implement a virtual VIEW for chunk assembly."
        )


def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline() -> None:
    """
    [GLOBAL-ARC-45] Strict Flat Relational Schema & Zero UNNEST on Isochrone pipeline (Aliases 25, 26, 27, 40).
    """
    checked_files = [
        Path("core/sql/step4_routing.sql"),
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py"),
        Path("core/logic_40_qa_hub.py")
    ]
    for fpath in checked_files:
        content = fpath.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0].split('--')[0] for line in content.splitlines()])
        assert "unnest(" not in clean_content.lower(), (
            f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.name}."
        )


def test_GLOBAL_ARC_46_no_psutil_in_telemetry() -> None:
    """
    [GLOBAL-ARC-46] Real-Time Docker Socket Telemetry (Zero psutil).
    """
    checked_files = [
        Path("steps/utils_execution.py"),
        Path("core/utils_execution.py"),
        Path("main.py"),
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py"),
        Path("core/logic_30_compute_metrics.py")
    ]
    for fpath in checked_files:
        content = fpath.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
        assert "import psutil" not in clean_content, (
            f"[GLOBAL-ARC-46] Architectural Violation: 'psutil' import found in {fpath.name}. Use Docker socket telemetry exclusively."
        )