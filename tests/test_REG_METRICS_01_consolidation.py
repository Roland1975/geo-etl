# tests/test_REG_METRICS_01_consolidation.py
# VERSION ID: TST40
import duckdb
import pytest
from core.logic_step_5 import Step5MetricsProcessor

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
    sits precisely on the boundary (overlap=1), triggering geometric inclusion in both Feature Store arrays.
    """
    
    # 1. Mocking Step 4: Coverage Matrix (1 origin covering 2 H3 cells)
    memory_db.execute("""
        CREATE TEMP TABLE mock_matrix AS 
        SELECT 
            111222333::BIGINT AS origin_h3,
            ST_GeomFromText('POINT(4.35 50.81)') AS origin_centroid,
            'pedestrian' AS costing,
            15 AS contour,
            {'cells': [888000111, 888000222]::BIGINT[], 'overlap': [0, 1]::TINYINT[]} AS coverage_res8
    """)
    
    # 2. Mocking Step 3: Spatial Feature Store
    # - Cell 888000111 holds poi_1 and poi_2
    # - Cell 888000222 holds poi_2 and poi_3
    # poi_2 is mathematically duplicated across the two physical arrays
    memory_db.execute("""
        CREATE TEMP TABLE mock_fs AS 
        SELECT 888000111::BIGINT AS h3_index, ['poi_1', 'poi_2']::VARCHAR[] AS places_ids
        UNION ALL
        SELECT 888000222::BIGINT AS h3_index, ['poi_2', 'poi_3']::VARCHAR[] AS places_ids
        UNION ALL
        SELECT 888000999::BIGINT AS h3_index, ['poi_4']::VARCHAR[] AS places_ids
    """)
    
    processor = Step5MetricsProcessor(memory_db)
    
    processor.process_metrics(
        matrix_expr="mock_matrix", 
        fs_expr="mock_fs", 
        output_table_name="out_metrics", 
        resolution=8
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
    memory_db.execute("""
        CREATE TEMP TABLE mock_matrix_empty AS 
        SELECT 
            999888777::BIGINT AS origin_h3,
            ST_GeomFromText('POINT(4.36 50.82)') AS origin_centroid,
            'pedestrian' AS costing,
            5 AS contour,
            {'cells': [555444333]::BIGINT[], 'overlap': [0]::TINYINT[]} AS coverage_res8
    """)
    
    # Feature store is empty for that cell (no rows or null array)
    memory_db.execute("CREATE TEMP TABLE mock_fs_empty AS SELECT 0::BIGINT AS h3_index, []::VARCHAR[] AS places_ids WHERE 1=0")
    
    processor = Step5MetricsProcessor(memory_db)
    processor.process_metrics("mock_matrix_empty", "mock_fs_empty", "out_metrics_empty", 8)
    
    res = memory_db.execute("SELECT origin_h3, accessible_places_count, accessible_places_ids FROM out_metrics_empty").fetchone()
    
    assert res is not None, "[REG-METRICS-01] Origin Drop Violation: Origin intersecting 0 POIs was erased."
    assert res[1] == 0, f"[REG-METRICS-01] Empty State Violation: Expected count 0, got {res[1]}."
    assert len(res[2]) == 0, "[REG-METRICS-01] Empty State Violation: Expected empty array."