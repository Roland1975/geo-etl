# tests/test_REG_GEN_GEO_01_bbox.py
# VERSION ID: TRG45
import duckdb
import pytest
from core.logic_step_1 import Step1Processor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_GEN_GEO_01_bbox_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEN-GEO-01] Strict BBOX Pre-Filtering.
    Strictly utilizes SSOT Mocks [GLOBAL-ARC-28] to ensure the Step 0 schema
    is physically accurate before evaluating the spatial pruning logic.
    """
    contract = ParquetContractValidator._get_step_contract("Step 0")
    
    rows = [
        {
            "id": "'in'", 
            "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", 
            "bbox": "{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.35, 'ymax': 50.81}",
            "theme": "'places'",
            "type": "'place'"
        },
        {
            "id": "'out'", 
            "geometry": "ST_GeomFromText('POINT(2.35 48.85)')", 
            "bbox": "{'xmin': 2.35, 'ymin': 48.85, 'xmax': 2.35, 'ymax': 48.85}",
            "theme": "'places'",
            "type": "'place'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_plc", contract, rows)
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.82], [8])
    processor.process_feature("mock_plc", "out_bbox", "places", "place")
    
    res_in = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'in'").fetchone()
    count_in = res_in[0] if res_in else 0
    
    res_out = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'out'").fetchone()
    count_out = res_out[0] if res_out else 0
    
    assert count_in == 1, "[REG-GEN-GEO-01] Spatial Filter Violation: Entity inside TOI was dropped."
    assert count_out == 0, "[REG-GEN-GEO-01] Spatial Filter Violation: Entity outside TOI survived."