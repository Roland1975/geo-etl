# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: TRF38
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

def test_REG_FLT_GEO_01_building_area(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-GEO-01] Geometric Pruning for Buildings.
    Validates that buildings strictly under 20.0 m² are physically dropped.
    """
    # DuckDB EPSG:3812 assumes meters.
    # large_valid: 5x5 polygon = 25.0 m2
    # small_dropped: 4x4 polygon = 16.0 m2
    memory_db.execute("""
        CREATE TEMP TABLE mock_bld AS 
        SELECT 'large_valid' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {'class': 'residential', 'confidence': 0.9} AS misc 
        UNION ALL 
        SELECT 'small_dropped' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {'class': 'residential', 'confidence': 0.9} AS misc
    """)
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_bld", "out_bld", "buildings", "building", categories_filter=["residential"], confidence_threshold=0.0)
    
    assert processor.verify_survival("out_bld", "large_valid"), "[REG-FLT-GEO-01] Geometric Filter Violation: Valid building (>= 20m2) was incorrectly dropped."
    assert processor.verify_elimination("out_bld", "small_dropped"), "[REG-FLT-GEO-01] Geometric Filter Violation: Building (< 20m2) improperly survived the filter."