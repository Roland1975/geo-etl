# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: TRF01
import duckdb
import pytest
from core.logic_step_2 import Step2Processor

def test_REG_FLT_SEM_01_semantic(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-SEM-01] Semantic Filter.
    """
    memory_db.execute("CREATE TEMP TABLE mock_sem AS SELECT 'valid' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {'categories': {'primary': 'restaurant'}} AS misc UNION ALL SELECT 'bad' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {'categories': {'primary': 'shop'}} AS misc")
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_sem", "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert processor.verify_survival("out_sem", "valid"), "[REG-FLT-SEM-01] Semantic Filter Violation."
    assert processor.verify_elimination("out_sem", "bad"), "[REG-FLT-SEM-01] Semantic Filter Violation."