# tests/global_arc/test_GLOBAL_ARC_23_anti_oom.py
# VERSION ID: 14

from pathlib import Path
import duckdb
import pytest

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import read_code_without_comments
from tests.utils_mock import ContractMockBuilder


def test_GLOBAL_ARC_23_anti_oom_massive_polygon(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-23] Anti-OOM Resource Confinement.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    contract = ParquetContractValidator._get_contract(
        "exec_ingest_overture_transit", theme="buildings", feature_type="building"
    )
    rows = [{
        "id": "'1'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))'))",
        "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_ocean", contract, rows)

    processor = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.81], [8], 5.0)
    processor.process_feature("mock_ocean", "out_ocean", "buildings", "building")

    res = memory_db.execute("SELECT COUNT(*) FROM out_ocean").fetchone()
    count = res[0] if res else 0
    assert count == 1, "[GLOBAL-ARC-23] Anti-OOM Violation: Massive polygon was improperly dropped or clipped to 0."


def test_GLOBAL_ARC_23_connection_tracker(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-23] Anti-OOM Resource Confinement.
    Validates the ConnectionTracker singleton registers and unregisters correctly.
    """
    from core.engine import get_duckdb_connection, ConnectionTracker
    tracker = ConnectionTracker()
    tracker.active_connections.clear()

    config = {
        "engine.mode": "memory",
        "engine.temp_dir": "data/temp_spill",
        "engine.max_memory_per_thread": "4GB",
        "engine.max_memory_global": "4GB"
    }
    conn = get_duckdb_connection(config, "test_ctx")

    assert "test_ctx" in tracker.active_connections, "Connection was not registered."
    conn.close()
    assert "test_ctx" not in tracker.active_connections, "Connection was not unregistered on close."


def test_GLOBAL_ARC_23_no_direct_duckdb_connect() -> None:
    """
    [GLOBAL-ARC-1] & [GLOBAL-ARC-23] Static Meta-Test: DuckDB Connection Factory Confinement.
    Scans core/, executors/, steps/, tools/, and main.py (excluding core/engine.py)
    to forbid direct calls to duckdb.connect(), ensuring 100% of connections pass
    through get_duckdb_connection() and ConnectionTracker.
    """
    target_files = [Path("main.py")]
    for folder in (Path("core"), Path("executors"), Path("steps"), Path("tools")):
        if folder.exists():
            target_files.extend(sorted(folder.rglob("*.py")))

    violations = []
    for py_file in target_files:
        if not py_file.exists() or py_file.as_posix() == "core/engine.py":
            continue
        clean_code = read_code_without_comments(py_file)
        for line_no, line in enumerate(clean_code.splitlines(), start=1):
            if "duckdb.connect(" in line:
                violations.append(f"{py_file.as_posix()}:{line_no}: {line.strip()}")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-1] & [GLOBAL-ARC-23] Direct 'duckdb.connect(' call detected outside core/engine.py. "
            "All connections MUST use get_duckdb_connection() to enforce PRAGMAs and ConnectionTracker:\n"
            + "\n".join(violations)
        )