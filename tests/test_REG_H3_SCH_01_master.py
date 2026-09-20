# tests/test_REG_H3_SCH_01_master.py
# VERSION ID: TRH01
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

def test_REG_H3_SCH_01_master_schema(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-H3-SCH-01] GeoParquet Master Schema validation.
    """
    memory_db.execute("CREATE TEMP TABLE mock_bld AS SELECT '1' AS id, ST_GeomFromText('POLYGON((4.35 50.81, 4.35 50.811, 4.351 50.811, 4.351 50.81, 4.35 50.81))') AS geometry, {'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.351, 'ymax': 50.811} AS bbox, 1 AS version, 'a' AS theme, 'b' AS type, {'__empty': true} AS misc")
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.82], [10])
    processor.process_feature("mock_bld", "out_bld", "buildings", "building")
    
    expected_schema = {"geometry": "GEOMETRY", "misc": "STRUCT", "h3_res10": "BIGINT[]"}
    assert processor.verify_schema_types("out_bld", expected_schema), "[REG-H3-SCH-01] Schema Violation."