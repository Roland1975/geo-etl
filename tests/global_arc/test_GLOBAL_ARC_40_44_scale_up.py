# tests/global_arc/test_GLOBAL_ARC_40_44_scale_up.py
# VERSION ID: 19

import ast
import re
from pathlib import Path
from typing import List
import pytest
import yaml

from core.engine import get_duckdb_connection
from core.utils_logging_cli import get_latest_doc_version
from tests.base_test import read_code_without_comments
from tests.conftest import get_mock_config


def _get_spec_perimeters(spec_id: str) -> List[str]:
    latest_ver = get_latest_doc_version()
    specs_dir = Path(f"docs/{latest_ver}/yaml/specs")
    for yf in sorted(specs_dir.rglob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
        for spec in data.get("specifications", []):
            if spec.get("id") == spec_id:
                return [str(p) for p in spec.get("perimeters", []) if str(p) != "GLOBAL"]
    return []


def test_GLOBAL_ARC_40_no_manual_garbage_collection() -> None:
    """
    [GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection.
    """
    forbidden_pattern = re.compile(r"gc\.collect\(\)")

    for directory in (Path("core"), Path("executors")):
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
    [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [GLOBAL-ARC-48] Dynamic AST & SSOT Concurrency Enforcement:
    1. Every stage whose core/logic_<stage>.py subclasses BaseMapReduceProcessor MUST invoke a concurrency pool
       (run_spawn_process_pool, run_thread_pool, process_resolutions_concurrently, or run_multi_resolution_workers)
       in its logic or executor module.
    2. Every stage declared in GLOBAL-ARC-48 perimeters (03_global_arc_scale_up.yaml) MUST implement
       _process_chunk, call init_worker_connection, and dispatch via run_spawn_process_pool.
    """
    base_proc_file = Path("core/base_processor.py")
    base_mr_file = Path("core/base_mapreduce_processor.py")
    assert base_proc_file.exists() and base_mr_file.exists(), "Missing base processor modules"
    base_content = read_code_without_comments(base_proc_file) + "\n" + read_code_without_comments(base_mr_file)

    assert "concurrent.futures.ThreadPoolExecutor" in base_content
    assert "concurrent.futures.ProcessPoolExecutor" in base_content
    assert 'multiprocessing.get_context("spawn")' in base_content or "multiprocessing.get_context('spawn')" in base_content
    assert "pa.set_cpu_count(1)" in base_content and "pa.set_io_thread_count(1)" in base_content

    for logic_file in sorted(Path("core").glob("logic_*.py")):
        tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
        is_map_reduce = any(
            isinstance(n, ast.ClassDef) and any(isinstance(b, ast.Name) and b.id == "BaseMapReduceProcessor" for b in n.bases)
            for n in ast.walk(tree)
        )
        if is_map_reduce:
            stage_id = logic_file.stem.replace("logic_", "", 1)
            exec_file = Path(f"executors/exec_{stage_id}.py")
            combined_code = read_code_without_comments(logic_file) + (
                "\n" + read_code_without_comments(exec_file) if exec_file.exists() else ""
            )
            has_pool_call = any(
                call in combined_code
                for call in (
                    "run_spawn_process_pool(",
                    "run_thread_pool(",
                    "process_resolutions_concurrently(",
                    "run_multi_resolution_workers("
                )
            )
            assert has_pool_call, (
                f"[GLOBAL-ARC-42] {logic_file.name} inherits from BaseMapReduceProcessor "
                f"but neither {logic_file.name} nor {exec_file.name} invokes a concurrency pool."
            )

    arc_48_stages = _get_spec_perimeters("GLOBAL-ARC-48")
    assert len(arc_48_stages) >= 4, "Expected at least 4 stages in GLOBAL-ARC-48 perimeters."
    for stage_id in arc_48_stages:
        logic_file = Path(f"core/logic_{stage_id}.py")
        assert logic_file.exists(), f"Missing {logic_file.as_posix()} declared in GLOBAL-ARC-48."
        clean_content = read_code_without_comments(logic_file)
        assert "BaseMapReduceProcessor" in clean_content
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
    assert threads_w is not None and int(threads_w[0]) == 1
    assert mem_w is not None and any(tok in str(mem_w[0]) for tok in ("1.8", "1.9", "2.0", "1907", "2000", "2048"))

    conn_worker.close()
    assert not worker_spill_dir.exists(), "[GLOBAL-ARC-23] Worker spill directory must be immediately deleted upon close()."

    conn_master = get_duckdb_connection(cfg, context_id="exec_polyfill_master")
    threads_m = conn_master.execute("SELECT current_setting('threads')").fetchone()
    assert threads_m is not None and int(threads_m[0]) == 28
    conn_master.close()


def test_GLOBAL_ARC_44_zero_ram_reduce_view() -> None:
    """
    [GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW dynamically synchronized with 03_global_arc_scale_up.yaml.
    """
    arc_44_stages = _get_spec_perimeters("GLOBAL-ARC-44")
    target_files = [Path("core/base_processor.py")] + [Path(f"core/logic_{s}.py") for s in arc_44_stages]
    forbidden_sql_regex = "CREA" + "TE" + r"\s+" + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet"
    expected_sql_regex = r"CREATE\s+(OR\s+REPLACE\s+TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT"

    for logic_file in target_files:
        assert logic_file.exists(), f"Missing {logic_file}"
        content = logic_file.read_text(encoding="utf-8")
        if re.search(forbidden_sql_regex, content, re.IGNORECASE):
            pytest.fail(f"[GLOBAL-ARC-44] Found physical materialized table from read_parquet in {logic_file.name}.")
        has_direct_view = re.search(expected_sql_regex, content, re.IGNORECASE) is not None
        has_delegated_view = "self.create_chunks_view(" in content
        assert has_direct_view or has_delegated_view, (
            f"[GLOBAL-ARC-44] {logic_file.name} must implement or invoke a virtual VIEW for chunk assembly."
        )


def test_GLOBAL_ARC_43_parquet_writer_throttling() -> None:
    """
    [GLOBAL-ARC-43] Parquet Writer Throttling (Anti-Spike).
    Verifies that all massive Parquet export modules enforce ROW_GROUP_SIZE
    and that all stages in GLOBAL-ARC-43 perimeters pass strict_row_group=True or ROW_GROUP_SIZE.
    """
    direct_copy_modules = [
        Path("executors/base_executor.py"),
        Path("core/logic_ingest_overture_transit.py"),
        Path("core/logic_build_entity_store.py"),
        Path("core/logic_build_entity_clipped_store.py"),
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py"),
        Path("core/logic_compute_metrics.py"),
    ]
    violations = []
    for mod in direct_copy_modules:
        if not mod.exists() or "ROW_GROUP_SIZE" not in read_code_without_comments(mod, strip_sql_comments=True):
            violations.append(f"{mod.as_posix()}: missing explicit ROW_GROUP_SIZE in Parquet COPY export")

    for stage_id in _get_spec_perimeters("GLOBAL-ARC-43"):
        exec_file = Path(f"executors/exec_{stage_id}.py")
        logic_file = Path(f"core/logic_{stage_id}.py")
        exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
        logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
        if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code:
            violations.append(f"{stage_id}: missing strict_row_group=True in {exec_file.name} and ROW_GROUP_SIZE in {logic_file.name}")

    if violations:
        pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))