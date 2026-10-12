# tests/test_REG_METRICS_01_consolidation.py
# VERSION ID: 05
import duckdb
import pytest
from pathlib import Path
from core.logic_30_consolidate_metrics import MetricsConsolidationProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config

@pytest.fixture
def memory_db() -> duckdb.DuckDBPyConnection:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    return conn

def test_REG_METRICS_01_anti_double_counting(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Validates the rigorous anti-double counting algorithm via `list(DISTINCT unnest())`.
    Simulates a Valhalla routing origin overlapping two distinct H3 cells where a POI (poi_2)
    and a building (bld_1) sit precisely on the boundary, triggering geometric inclusion in both Feature Store arrays.
    Strictly enforces SSOT Mocks [GLOBAL-ARC-28]. Includes Expanded Multimodal Counting.
    """
    # 1. Mocking Step 25: Macro Coverage Matrix (1 origin covering 2 H3 cells at Res 10)
    contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=10)
    rows_iso = [
        {"origin_h3_res10": "111222333::BIGINT", "costing": "'pedestrian'", "contour": "15", "h3_cell_res10": "888000111::BIGINT", "parent_h3_res9": "999::BIGINT"},
        {"origin_h3_res10": "111222333::BIGINT", "costing": "'pedestrian'", "contour": "15", "h3_cell_res10": "888000222::BIGINT", "parent_h3_res9": "999::BIGINT"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_matrix", contract_iso, rows_iso)
    matrix_path = tmp_path / "mock_matrix.parquet"
    memory_db.execute(f"COPY mock_matrix TO '{matrix_path.as_posix()}' (FORMAT PARQUET)")
    
    # 2. Mocking Step 20: Spatial Feature Store
    # - Cell 888000111 holds poi_1, poi_2
    # - Cell 888000222 holds poi_2, poi_3
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [
        {"h3_index": "888000111::BIGINT", "places_ids": "['poi_1', 'poi_2']::VARCHAR[]"},
        {"h3_index": "888000222::BIGINT", "places_ids": "['poi_2', 'poi_3']::VARCHAR[]"},
        {"h3_index": "888000999::BIGINT", "places_ids": "['poi_4']::VARCHAR[]"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    fs_path = tmp_path / "mock_fs.parquet"
    memory_db.execute(f"COPY mock_fs TO '{fs_path.as_posix()}' (FORMAT PARQUET)")

    # 3. Mocking Alias 27: Spatial Lookups
    contract_lookup = ParquetContractValidator._get_contract("exec_27_build_spatial_lookups", feature_type="building_to_h3")
    rows_lookup = [
        {"entity_id": "'bld_1'", "h3_res10": "888000111::BIGINT"},
        {"entity_id": "'bld_1'", "h3_res10": "888000222::BIGINT"},
        {"entity_id": "'bld_2'", "h3_res10": "888000999::BIGINT"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_lookup_bld", contract_lookup, rows_lookup)
    lookup_path = tmp_path / "mock_lookup_bld.parquet"
    memory_db.execute(f"COPY mock_lookup_bld TO '{lookup_path.as_posix()}' (FORMAT PARQUET)")
    
    processor = MetricsConsolidationProcessor(memory_db, config=get_mock_config())
    
    processor.process_metrics(
        matrix_expr=f"read_parquet('{matrix_path.as_posix()}')", 
        fs_expr=f"read_parquet('{fs_path.as_posix()}')", 
        lookups={"building_to_h3": f"read_parquet('{lookup_path.as_posix()}')"},
        output_table_name="out_metrics", 
        target_res=10
    )
    
    # 4. Assertions
    res = memory_db.execute("SELECT accessible_places_count, accessible_places_ids, accessible_buildings_count, accessible_buildings_ids FROM out_metrics").fetchone()
    
    assert res is not None, "[REG-METRICS-01] Consolidation Violation: Output table is empty."
    
    count_p, ids_array_p, count_b, ids_array_b = res
    
    # Strictly expect 3 (poi_1, poi_2, poi_3) and not 4.
    assert count_p == 3, f"[REG-METRICS-01] Double Counting Violation: Expected 3 unique places, got {count_p}."
    assert count_b == 1, f"[REG-METRICS-01] Double Counting Violation: Expected 1 unique building, got {count_b}."
    
    # Validate array integrity
    assert "poi_1" in ids_array_p, "[REG-METRICS-01] Array Integrity Violation: poi_1 missing."
    assert "poi_2" in ids_array_p, "[REG-METRICS-01] Array Integrity Violation: poi_2 missing."
    assert "poi_3" in ids_array_p, "[REG-METRICS-01] Array Integrity Violation: poi_3 missing."
    assert "poi_4" not in ids_array_p, "[REG-METRICS-01] EQUI-JOIN Violation: Out of bounds POI included."
    
    assert "bld_1" in ids_array_b, "[REG-METRICS-01] Array Integrity Violation: bld_1 missing."
    assert "bld_2" not in ids_array_b, "[REG-METRICS-01] EQUI-JOIN Violation: Out of bounds Building included."

def test_REG_METRICS_01_empty_origins_preserved(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Validates that a valid routed origin intersecting NO POIs natively survives the process
    and correctly defaults to a count of 0 and an empty array instead of being dropped by the JOIN.
    """
    # Matrix
    contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=10)
    rows_iso = [{"origin_h3_res10": "999888777::BIGINT", "costing": "'pedestrian'", "contour": "5", "h3_cell_res10": "555444333::BIGINT", "parent_h3_res9": "999::BIGINT"}]
    ContractMockBuilder.create_table(memory_db, "mock_matrix_empty", contract_iso, rows_iso)
    matrix_path = tmp_path / "mock_matrix_empty.parquet"
    memory_db.execute(f"COPY mock_matrix_empty TO '{matrix_path.as_posix()}' (FORMAT PARQUET)")
    
    # Feature store is empty natively via ContractMockBuilder
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    ContractMockBuilder.create_table(memory_db, "mock_fs_empty", contract_fs, rows=[])
    fs_path = tmp_path / "mock_fs_empty.parquet"
    memory_db.execute(f"COPY mock_fs_empty TO '{fs_path.as_posix()}' (FORMAT PARQUET)")
    
    processor = MetricsConsolidationProcessor(memory_db, config=get_mock_config())
    processor.process_metrics(
        matrix_expr=f"read_parquet('{matrix_path.as_posix()}')", 
        fs_expr=f"read_parquet('{fs_path.as_posix()}')", 
        lookups={}, 
        output_table_name="out_metrics_empty", 
        target_res=10
    )
    
    res = memory_db.execute("SELECT origin_h3_res10, accessible_places_count, accessible_places_ids FROM out_metrics_empty").fetchone()
    
    assert res is not None, "[REG-METRICS-01] Origin Drop Violation: Origin intersecting 0 POIs was erased."
    assert res[1] == 0, f"[REG-METRICS-01] Empty State Violation: Expected count 0, got {res[1]}."
    assert len(res[2]) == 0, "[REG-METRICS-01] Empty State Violation: Expected empty array."