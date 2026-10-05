# tests/test_GLOBAL_ARC_37_type_erosion.py
# VERSION ID: 04
import duckdb
from core.logic_step_1 import Step1Processor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_GLOBAL_ARC_37_anti_type_erosion(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion).
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    contract = ParquetContractValidator._get_step_contract("Step 0")
    rows = [{
        "id": "'test_erosion'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.35 50.81, 4.35 50.82, 4.36 50.82, 4.36 50.81, 4.35 50.81))'))",
        "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe', 'confidence': 0.9}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step0", contract, rows)
    
    processor_1 = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.83], [8])
    processor_1.process_feature("mock_step0", "out_step1", "places", "place")
    
    schema = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_step1").fetchall()}
    assert schema["geometry"].startswith("GEOMETRY"), "[GLOBAL-ARC-37] Type Erosion: GEOMETRY downgraded to BLOB."
    assert schema["misc"].startswith("STRUCT"), "[GLOBAL-ARC-37] Type Erosion: STRUCT bypassed."