# tests/test_REG_PLC_QUAL_01_confidence.py
# VERSION ID: TRP01
import duckdb
import pytest
from core.logic_step_2 import Step2Processor

def test_REG_PLC_QUAL_01_confidence(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-PLC-QUAL-01] Confidence Filter.
    """
    memory_db.execute("CREATE TEMP TABLE mock_conf AS SELECT 'valid' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'a' AS theme, 'b' AS type, 1 AS version, {'confidence': 0.9} AS misc UNION ALL SELECT 'low' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'a' AS theme, 'b' AS type, 1 AS version, {'confidence': 0.4} AS misc")
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_conf", "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.7)
    
    assert processor.verify_survival("out_conf", "valid"), "[REG-PLC-QUAL-01] Confidence Filter Violation."
    assert processor.verify_elimination("out_conf", "low"), "[REG-PLC-QUAL-01] Confidence Filter Violation."