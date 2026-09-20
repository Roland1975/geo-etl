# tests/test_GLOBAL_ARC_22_degradation.py
# VERSION ID: TGA22
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

def test_GLOBAL_ARC_22_degradation_rejection(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-22] Geometric Degradation Resilience.
    A Polygon touching the bounding box edge creates a LineString. It MUST be rejected safely.
    """
    memory_db.execute("CREATE TEMP TABLE mock_edge AS SELECT '1' AS id, ST_Multi(ST_GeomFromText('POLYGON((4.34 50.81, 4.37 50.81, 4.37 50.82, 4.34 50.82, 4.34 50.81))')) AS geometry, {'xmin': 4.34, 'ymin': 50.81, 'xmax': 4.37, 'ymax': 50.82} AS bbox, 'bld' AS theme, 'bld' AS type, 1 AS version, {'__empty': true} AS misc")
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.805], [8]) 
    processor.process_feature("mock_edge", "out_deg", "bld", "bld")
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_deg").fetchone()
    count = res[0] if res else 0
    assert count == 0, f"[GLOBAL-ARC-22] Violation: Expected 0 rows due to geometric degradation, found {count}."