# tests/test_REG_METRICS_01_consolidation.py
# VERSION ID: TST51
import duckdb
import pytest
from core.logic_step_5 import Step5MetricsProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

@pytest.fixture
def memory_db() -> duckdb.DuckDBPyConnection:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    return conn

def test_REG_METRICS_01_anti_double_counting(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Validates the rigorous anti-double counting algorithm via `list(DISTINCT unnest())`.
    Simulates a Valhalla routing origin overlapping two distinct H3 cells where a POI (poi_2)
    sits precisely on the boundary, triggering geometric inclusion in both Feature Store arrays.
    Adapted for Flattened Macro/Micro Schema (INNER JOIN on h3_cell_res9).
    Strictly enforces SSOT Mocks [GLOBAL-ARC-28].
    """
    # 1. Mocking Step 4: Macro Coverage Matrix (1 origin covering 2 H3 cells at Res 9)
    contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows_iso = [
        {"origin_h3": "111222333::BIGINT", "costing": "'pedestrian'", "contour": "15", "h3_cell_res9": "888000111::BIGINT"},
        {"origin_h3": "111222333::BIGINT", "costing": "'pedestrian'", "contour": "15", "h3_cell_res9": "888000222::BIGINT"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_matrix", contract_iso, rows_iso)
    
    # 2. Mocking Step 3: Spatial Feature Store
    # - Cell 888000111 holds poi_1 and poi_2
    # - Cell 888000222 holds poi_2 and poi_3
    # poi_2 is mathematically duplicated across the two physical arrays
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [
        {"h3_index": "888000111::BIGINT", "places_ids": "['poi_1', 'poi_2']::VARCHAR[]"},
        {"h3_index": "888000222::BIGINT", "places_ids": "['poi_2', 'poi_3']::VARCHAR[]"},
        {"h3_index": "888000999::BIGINT", "places_ids": "['poi_4']::VARCHAR[]"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    
    processor = Step5MetricsProcessor(memory_db)
    
    processor.process_metrics(
        matrix_expr="mock_matrix", 
        fs_expr="mock_fs", 
        output_table_name="out_metrics", 
        target_res=9
    )
    
    # 3. Assertions
    res = memory_db.execute("SELECT accessible_places_count, accessible_places_ids FROM out_metrics").fetchone()
    
    assert res is not None, "[REG-METRICS-01] Consolidation Violation: Output table is empty."
    
    count, ids_array = res
    
    # Strictly expect 3 (poi_1, poi_2, poi_3) and not 4.
    assert count == 3, f"[REG-METRICS-01] Double Counting Violation: Expected 3 unique places, got {count}."
    
    # Validate array integrity
    assert "poi_1" in ids_array, "[REG-METRICS-01] Array Integrity Violation: poi_1 missing."
    assert "poi_2" in ids_array, "[REG-METRICS-01] Array Integrity Violation: poi_2 missing."
    assert "poi_3" in ids_array, "[REG-METRICS-01] Array Integrity Violation: poi_3 missing."
    assert "poi_4" not in ids_array, "[REG-METRICS-01] EQUI-JOIN Violation: Out of bounds POI included."
    assert len(ids_array) == 3, "[REG-METRICS-01] Double Counting Violation: The resulting ID array contains duplicates."

def test_REG_METRICS_01_empty_origins_preserved(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Validates that a valid routed origin intersecting NO POIs natively survives the process
    and correctly defaults to a count of 0 and an empty array instead of being dropped by the JOIN.
    """
    # Matrix
    contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows_iso = [{"origin_h3": "999888777::BIGINT", "costing": "'pedestrian'", "contour": "5", "h3_cell_res9": "555444333::BIGINT"}]
    ContractMockBuilder.create_table(memory_db, "mock_matrix_empty", contract_iso, rows_iso)
    
    # Feature store is empty for that cell (no rows)
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    ContractMockBuilder.create_table(memory_db, "mock_fs_populated", contract_fs, [{"h3_index": "0::BIGINT"}])
    
    # [GLOBAL-ARC-28] Using a VIEW to emulate the Empty State cleanly without creating unauthorized physical mock tables.
    memory_db.execute("CREATE VIEW empty_fs_view AS SELECT * FROM mock_fs_populated WHERE 1=0")
    
    processor = Step5MetricsProcessor(memory_db)
    processor.process_metrics("mock_matrix_empty", "empty_fs_view", "out_metrics_empty", 9)
    
    res = memory_db.execute("SELECT origin_h3, accessible_places_count, accessible_places_ids FROM out_metrics_empty").fetchone()
    
    assert res is not None, "[REG-METRICS-01] Origin Drop Violation: Origin intersecting 0 POIs was erased."
    assert res[1] == 0, f"[REG-METRICS-01] Empty State Violation: Expected count 0, got {res[1]}."
    assert len(res[2]) == 0, "[REG-METRICS-01] Empty State Violation: Expected empty array."