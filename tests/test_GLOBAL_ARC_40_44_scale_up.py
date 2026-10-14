# tests/test_GLOBAL_ARC_40_44_scale_up.py
# VERSION ID: 09
import pytest
import re
from pathlib import Path
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config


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
    [GLOBAL-ARC-48] GIL Destruction via ProcessPoolExecutor with 'spawn' context and PyArrow 1-thread confinement
    on CPU-bound geometry and H3 indexing stages (Alias 10, Alias 26 & Alias 27).
    """
    thread_pool_files = [
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_30_compute_metrics.py")
    ]
    process_pool_files = [
        Path("core/logic_10_build_entity_store.py"),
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
        assert 'multiprocessing.get_context("spawn")' in clean_content or "multiprocessing.get_context('spawn')" in clean_content, (
            f"[GLOBAL-ARC-48] {logic_file.name} must explicitly use multiprocessing.get_context('spawn') to prevent POSIX fork() deadlocks."
        )
        assert "pa.set_cpu_count(1)" in clean_content and "pa.set_io_thread_count(1)" in clean_content, (
            f"[GLOBAL-ARC-48] {logic_file.name} must throttle PyArrow threads (set_cpu_count(1)) inside spawned workers."
        )
        assert "._process_chunk" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must isolate logic in `_process_chunk`."
        )


def test_GLOBAL_ARC_42_asymmetric_worker_ram_and_threads(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-42] & [GLOBAL-ARC-23] Validates asymmetric RAM & thread allocation in core/engine.py
    and verifies immediate spill directory cleanup when a worker connection closes.
    """
    cfg = get_mock_config()
    cfg["engine.mode"] = "disk"
    cfg["engine.temp_dir"] = (tmp_path / "spill").as_posix()
    cfg["global.cpu_max_workers"] = 28
    cfg["engine.max_memory_per_thread"] = "12GB"
    cfg["engine.max_memory_global"] = "64GB"

    # 1. Worker connection: must be capped at floor(64 / 28) = 2GB and 1 thread
    conn_worker = get_duckdb_connection(cfg, context_id="polyfill_worker_0")
    worker_spill_dir = tmp_path / "spill" / "polyfill_worker_0"
    assert worker_spill_dir.exists(), "[GLOBAL-ARC-42] Worker spill directory was not created."

    threads_w = conn_worker.execute("SELECT current_setting('threads')").fetchone()
    mem_w = conn_worker.execute("SELECT current_setting('memory_limit')").fetchone()
    assert threads_w is not None
    assert int(threads_w[0]) == 1, f"Expected worker threads=1, got {threads_w[0]}"

    assert mem_w is not None
    mem_w_str = str(mem_w[0])
    assert any(tok in mem_w_str for tok in ("1.8", "1.9", "2.0", "1907", "2000", "2048")), (
        f"[GLOBAL-ARC-42] Worker memory limit was not dynamically bounded to ~2GB: got {mem_w_str}"
    )

    conn_worker.close()
    assert not worker_spill_dir.exists(), (
        "[GLOBAL-ARC-23] Worker spill directory must be immediately deleted upon close()."
    )

    # 2. Master connection: must receive full cpu_max_workers (28) for fast Z-Order sorting
    conn_master = get_duckdb_connection(cfg, context_id="exec_polyfill_master")
    threads_m = conn_master.execute("SELECT current_setting('threads')").fetchone()
    assert threads_m is not None
    assert int(threads_m[0]) == 28, f"Expected master threads=28, got {threads_m[0]}"
    conn_master.close()


def test_GLOBAL_ARC_41_50_contiguous_z_order_range_partitioning() -> None:
    """
    [GLOBAL-ARC-41] & [GLOBAL-ARC-50] Verifies that Alias 27 (Hull Smoothing) and Alias 30 (Metrics Map)
    partition work across contiguous Z-Order ranges of origin_h3_res10 (min_orig / max_orig)
    and never partition on parent_h3_res9.
    """
    for fpath in [Path("core/logic_27_smooth_isochrones.py"), Path("core/logic_30_compute_metrics.py")]:
        content = fpath.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
        assert "origin_h3_res10 >=" in clean_content and "origin_h3_res10 <=" in clean_content, (
            f"[GLOBAL-ARC-50] {fpath.name} must filter batches using contiguous Z-Order range predicates on origin_h3_res10."
        )
        assert "parent_h3_res9 IN" not in clean_content, (
            f"[GLOBAL-ARC-41] {fpath.name} must not partition workers on target cell parent_h3_res9 (causes x6-x8 origin duplication)."
        )


def test_GLOBAL_ARC_44_zero_ram_reduce_view() -> None:
    """
    [GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW.
    """
    target_files = [
        Path("core/logic_10_build_entity_store.py"),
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
        Path("core/logic_10_build_entity_store.py"),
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