# tests/test_GLOBAL_ARC_22_degradation.py
# VERSION ID: TGA45
import duckdb
import pytest
from core.logic_step_1 import Step1Processor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_22_degradation_rejection(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-22] Geometric Degradation Resilience.
    A Polygon touching the bounding box edge creates a LineString. It MUST be rejected safely.
    Strictly enforces [GLOBAL-ARC-28] using ContractMockBuilder to build the initial state.
    """
    # Step 0 Contract handles the raw WGS84 pre-reprojection geometries
    contract = ParquetContractValidator._get_step_contract("Step 0")
    
    rows = [{
        "id": "'1'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.34 50.81, 4.37 50.81, 4.37 50.82, 4.34 50.82, 4.34 50.81))'))",
        "bbox": "{'xmin': 4.34, 'ymin': 50.81, 'xmax': 4.37, 'ymax': 50.82}",
        "theme": "'bld'",
        "type": "'bld'"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_edge", contract, rows)
    
    processor = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.805], [8]) 
    processor.process_feature("mock_edge", "out_deg", "bld", "bld")
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_deg").fetchone()
    count = res[0] if res else 0
    assert count == 0, f"[GLOBAL-ARC-22] Violation: Expected 0 rows due to geometric degradation, found {count}."