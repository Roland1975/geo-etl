# tests/global_arc/test_GLOBAL_ARC_40_44_scale_up.py
# VERSION ID: 15

import pytest
import re
from pathlib import Path
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_40_no_manual_garbage_collection() -> None:
    """
    [GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection.
    """
    forbidden_pattern = re.compile(r"gc\.collect\(\)")

    directories = [Path("core"), Path("executors")]
    for directory in directories:
        if not directory.exists():
            continue
        for py_file in directory.rglob("*.py"):
            clean_content = read_code_without_comments(py_file)
            if forbidden_pattern.search(clean_content):
                pytest.fail(
                    f"[GLOBAL-ARC-40] Architecture Violation: Manual gc.collect() found in {py_file.name}. "
                    f"Rely on lexical scoping instead."
                )


def test_GLOBAL_ARC_42_and_48_concurrency_executors_enforcement() -> None:
    """
    [GLOBAL-ARC-31] & [GLOBAL-ARC-42] Anti-MVCC Map-Reduce Zero-MVCC Architecture via BaseMapReduceProcessor.
    [GLOBAL-ARC-48] GIL Destruction via ProcessPoolExecutor with 'spawn' context and PyArrow 1-thread confinement
    on CPU-bound geometry and H3 indexing stages (build_entity_store, polyfill_isochrones & smooth_isochrones).
    """
    base_proc_file = Path("core/base_processor.py")
    assert base_proc_file.exists(), "Missing core/base_processor.py"
    base_content = read_code_without_comments(base_proc_file)

    assert "concurrent.futures.ThreadPoolExecutor" in base_content, (
        "[GLOBAL-ARC-42] core/base_processor.py must implement ThreadPoolExecutor."
    )
    assert "concurrent.futures.ProcessPoolExecutor" in base_content, (
        "[GLOBAL-ARC-48] core/base_processor.py must implement ProcessPoolExecutor."
    )
    assert 'multiprocessing.get_context("spawn")' in base_content or "multiprocessing.get_context('spawn')" in base_content, (
        "[GLOBAL-ARC-48] core/base_processor.py must explicitly use multiprocessing.get_context('spawn')."
    )
    assert "pa.set_cpu_count(1)" in base_content and "pa.set_io_thread_count(1)" in base_content, (
        "[GLOBAL-ARC-48] core/base_processor.py must throttle PyArrow threads (set_cpu_count(1)) inside init_worker_connection."
    )

    thread_pool_files = [
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_compute_metrics.py")
    ]
    process_pool_files = [
        Path("core/logic_build_entity_store.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py")
    ]

    for logic_file in thread_pool_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        clean_content = read_code_without_comments(logic_file)
        assert "BaseMapReduceProcessor" in clean_content, (
            f"[GLOBAL-ARC-31] {logic_file.name} must inherit from BaseMapReduceProcessor."
        )
        assert "self.run_thread_pool(" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must delegate ThreadPool execution via self.run_thread_pool()."
        )
        assert "def _process_chunk" in clean_content and "self._process_chunk" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must isolate worker logic in `_process_chunk`."
        )

    for logic_file in process_pool_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        clean_content = read_code_without_comments(logic_file)
        assert "BaseMapReduceProcessor" in clean_content, (
            f"[GLOBAL-ARC-31] {logic_file.name} must inherit from BaseMapReduceProcessor."
        )
        assert "self.run_spawn_process_pool(" in clean_content, (
            f"[GLOBAL-ARC-48] {logic_file.name} must delegate spawn ProcessPool execution via self.run_spawn_process_pool()."
        )
        assert "init_worker_connection(" in clean_content, (
            f"[GLOBAL-ARC-48] {logic_file.name} must confine worker threads via BaseMapReduceProcessor.init_worker_connection()."
        )
        assert "def _process_chunk" in clean_content and "self._process_chunk" in clean_content, (
            f"[GLOBAL-ARC-42] {logic_file.name} must isolate worker logic in `_process_chunk`."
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

    conn_master = get_duckdb_connection(cfg, context_id="exec_polyfill_master")
    threads_m = conn_master.execute("SELECT current_setting('threads')").fetchone()
    assert threads_m is not None
    assert int(threads_m[0]) == 28, f"Expected master threads=28, got {threads_m[0]}"
    conn_master.close()


def test_GLOBAL_ARC_44_zero_ram_reduce_view() -> None:
    """
    [GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW (centralized in BaseProcessor.create_chunks_view).
    """
    target_files = [
        Path("core/base_processor.py"),
        Path("core/logic_build_entity_store.py"),
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py"),
        Path("core/logic_assemble_metrics.py")
    ]
    forbidden_sql_regex = "CREA" + "TE" + r"\s+" + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet"
    expected_sql_regex = r"CREATE\s+(OR\s+REPLACE\s+TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT"

    for logic_file in target_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        content = logic_file.read_text(encoding="utf-8")

        if re.search(forbidden_sql_regex, content, re.IGNORECASE):
            pytest.fail(
                f"[GLOBAL-ARC-44] Architecture Violation: Found physical materialized table in {logic_file.name}. "
                f"You MUST use a virtual view for zero-RAM streaming."
            )

        has_direct_view = re.search(expected_sql_regex, content, re.IGNORECASE) is not None
        has_delegated_view = "self.create_chunks_view(" in content
        assert has_direct_view or has_delegated_view, (
            f"[GLOBAL-ARC-44] Architecture Violation: {logic_file.name} must implement or invoke a virtual VIEW for chunk assembly."
        )

def test_GLOBAL_ARC_43_parquet_writer_throttling() -> None:
    """
    [GLOBAL-ARC-43] Parquet Writer Throttling (Anti-Spike).
    Verifies that all massive Parquet export modules explicitly enforce ROW_GROUP_SIZE
    during COPY ... (FORMAT PARQUET) and that AssembleMetricsExecutor enforces strict_row_group=True.
    """
    direct_copy_modules = [
        Path("executors/base_executor.py"),
        Path("core/logic_ingest_overture_transit.py"),
        Path("core/logic_build_entity_store.py"),
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py"),
        Path("core/logic_compute_metrics.py")
    ]
    violations = []
    for mod in direct_copy_modules:
        if not mod.exists():
            violations.append(f"Missing module: {mod.as_posix()}")
            continue
        clean_code = read_code_without_comments(mod, strip_sql_comments=True)
        if "ROW_GROUP_SIZE" not in clean_code:
            violations.append(f"{mod.as_posix()}: missing explicit ROW_GROUP_SIZE in Parquet COPY export")

    assemble_exec = Path("executors/exec_assemble_metrics.py")
    if not assemble_exec.exists():
        violations.append(f"Missing module: {assemble_exec.as_posix()}")
    else:
        clean_assemble = read_code_without_comments(assemble_exec)
        if "strict_row_group=True" not in clean_assemble:
            violations.append(f"{assemble_exec.as_posix()}: missing strict_row_group=True in export_and_validate call")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations)
        )