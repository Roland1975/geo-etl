# tests/test_REG_GEN_GEO_01_bbox.py
# VERSION ID: TRG01
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

def test_REG_GEN_GEO_01_bbox_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEN-GEO-01] Strict BBOX Pre-Filtering.
    """
    memory_db.execute("CREATE TEMP TABLE mock_plc AS SELECT 'in' AS id, ST_GeomFromText('POINT(4.35 50.81)') AS geometry, {'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.35, 'ymax': 50.81} AS bbox, 1 AS version, 'a' AS theme, 'b' AS type, {'__empty': true} AS misc UNION ALL SELECT 'out' AS id, ST_GeomFromText('POINT(2.35 48.85)') AS geometry, {'xmin': 2.35, 'ymin': 48.85, 'xmax': 2.35, 'ymax': 48.85} AS bbox, 1 AS version, 'a' AS theme, 'b' AS type, {'__empty': true} AS misc")
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.82], [8])
    processor.process_feature("mock_plc", "out_bbox", "places", "place")
    
    res_in = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'in'").fetchone()
    count_in = res_in[0] if res_in else 0
    
    res_out = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'out'").fetchone()
    count_out = res_out[0] if res_out else 0
    
    assert count_in == 1, "[REG-GEN-GEO-01] Spatial Filter Violation."
    assert count_out == 0, "[REG-GEN-GEO-01] Spatial Filter Violation."