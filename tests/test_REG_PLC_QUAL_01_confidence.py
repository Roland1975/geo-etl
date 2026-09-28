# tests/test_REG_PLC_QUAL_01_confidence.py
# VERSION ID: TRP43
import duckdb
import pytest
from core.logic_step_2 import Step2Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils_assertions import verify_survival, verify_elimination
from tests.conftest import ContractMockBuilder

def test_REG_PLC_QUAL_01_confidence(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-PLC-QUAL-01] Confidence Filter.
    Utilizes ContractMockBuilder to ensure schema consistency.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    
    rows = [
        {
            "id": "'valid'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'confidence': 0.9}",
            "qgis_misc_str": "'{}'"
        },
        {
            "id": "'low'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'confidence': 0.4}",
            "qgis_misc_str": "'{}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_conf", contract, rows)
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_conf", "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.7)
    
    assert verify_survival(memory_db, "out_conf", "valid"), "[REG-PLC-QUAL-01] Confidence Filter Violation: Valid entity dropped."
    assert verify_elimination(memory_db, "out_conf", "low"), "[REG-PLC-QUAL-01] Confidence Filter Violation: Low confidence entity survived."