# tests/test_REG_METRICS_01_consolidation.py
# VERSION ID: 07
import duckdb
import pytest
from pathlib import Path
from core.logic_30_compute_metrics import MetricsComputeProcessor
from core.logic_32_assemble_metrics import MetricsAssembleProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config


@pytest.fixture
def memory_db() -> duckdb.DuckDBPyConnection:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    return conn


def test_REG_METRICS_01_flat_relational_schema(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-METRICS-01] & [GLOBAL-ARC-45] Map-Reduce Metrics Engine.
    Validates the EQUI-JOIN on Z-Ordered flat relational schemas (valhalla_flat_h3 & Feature Store).
    """
    # 1. Mocking Alias 26: Flat H3 Coverage Matrix (valhalla_flat_h3)
    contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
    rows_iso = [
        {
            "origin_h3_res10": "111222333::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "isochrone_h3_cell": "888000111::BIGINT",
            "parent_h3_res9": "999::BIGINT"
        },
        {
            "origin_h3_res10": "111222333::BIGINT",
            "costing": "'pedestrian'",
            "contour": "15",
            "isochrone_h3_cell": "888000222::BIGINT",
            "parent_h3_res9": "999::BIGINT"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_matrix", contract_iso, rows_iso)
    matrix_path = tmp_path / "mock_matrix.parquet"
    memory_db.execute(f"COPY mock_matrix TO '{matrix_path.as_posix()}' (FORMAT PARQUET)")

    # 2. Mocking Alias 20: Vertical Feature Store [GLOBAL-ARC-45]
    # poi_2 spans across two cells (888000111 and 888000222)
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [
        {"h3_index": "888000111::BIGINT", "entity_id": "'poi_1'", "theme": "'places'", "type": "'place'"},
        {"h3_index": "888000111::BIGINT", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'"},
        {"h3_index": "888000111::BIGINT", "entity_id": "'bld_1'", "theme": "'buildings'", "type": "'building'"},
        {"h3_index": "888000222::BIGINT", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'"},
        {"h3_index": "888000222::BIGINT", "entity_id": "'poi_3'", "theme": "'places'", "type": "'place'"},
        {"h3_index": "888000999::BIGINT", "entity_id": "'poi_4'", "theme": "'places'", "type": "'place'"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    fs_path = tmp_path / "mock_fs.parquet"
    memory_db.execute(f"COPY mock_fs TO '{fs_path.as_posix()}' (FORMAT PARQUET)")

    chunks_dir = tmp_path / "chunks"

    # MAP PHASE (Alias 30)
    processor_map = MetricsComputeProcessor(memory_db, config=get_mock_config())
    processor_map.process_metrics(
        matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
        fs_expr=f"read_parquet('{fs_path.as_posix()}')",
        chunks_dir=chunks_dir
    )

    # REDUCE PHASE (Alias 32)
    processor_reduce = MetricsAssembleProcessor(memory_db)
    processor_reduce.process_reduce(chunks_dir=chunks_dir, output_table_name="out_metrics")

    # Assertions
    res = memory_db.execute(
        "SELECT accessible_places_count, accessible_transit_stops_count, accessible_buildings_count FROM out_metrics"
    ).fetchone()

    assert res is not None, "Consolidation Violation: Output table is empty."
    count_p, count_t, count_b = res

    assert count_p == 3, f"Double Counting Violation: Expected 3 unique places, got {count_p}."
    assert count_t == 0, f"Expected 0 transit stops, got {count_t}."
    assert count_b == 1, f"Double Counting Violation: Expected 1 unique building, got {count_b}."


def test_REG_METRICS_01_empty_origins_preserved(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Validates that a valid routed origin intersecting NO POIs natively survives the process
    and correctly defaults to a count of 0.
    """
    contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
    rows_iso = [{
        "origin_h3_res10": "999888777::BIGINT",
        "costing": "'pedestrian'",
        "contour": "5",
        "isochrone_h3_cell": "555444333::BIGINT",
        "parent_h3_res9": "999::BIGINT"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_matrix_empty", contract_iso, rows_iso)
    matrix_path = tmp_path / "mock_matrix_empty.parquet"
    memory_db.execute(f"COPY mock_matrix_empty TO '{matrix_path.as_posix()}' (FORMAT PARQUET)")

    contract_fs = ParquetContractValidator.get_node_schema_contract()
    ContractMockBuilder.create_table(memory_db, "mock_fs_empty", contract_fs, rows=[])
    fs_path = tmp_path / "mock_fs_empty.parquet"
    memory_db.execute(f"COPY mock_fs_empty TO '{fs_path.as_posix()}' (FORMAT PARQUET)")

    chunks_dir = tmp_path / "chunks_empty"

    processor_map = MetricsComputeProcessor(memory_db, config=get_mock_config())
    processor_map.process_metrics(
        matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
        fs_expr=f"read_parquet('{fs_path.as_posix()}')",
        chunks_dir=chunks_dir
    )

    processor_reduce = MetricsAssembleProcessor(memory_db)
    processor_reduce.process_reduce(chunks_dir=chunks_dir, output_table_name="out_metrics_empty")

    res = memory_db.execute("SELECT origin_h3_res10, accessible_places_count FROM out_metrics_empty").fetchone()

    assert res is not None, "Origin Drop Violation: Origin intersecting 0 POIs was erased."
    assert res[1] == 0, f"Empty State Violation: Expected count 0, got {res[1]}."