# tests/reg/test_REG_PLC_QUAL_01_confidence.py
# VERSION ID: 05
import duckdb
import pytest
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_assertions import verify_survival, verify_elimination
from tests.utils_mock import ContractMockBuilder

def test_REG_PLC_QUAL_01_confidence(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-PLC-QUAL-01] Confidence Filter.
    Tests the native extraction from the nested JSON.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {"id": "'valid'", "theme": "'places'", "type": "'place'", "misc": "{'category': 'cafe', 'confidence': 0.9}"},
        {"id": "'low'", "theme": "'places'", "type": "'place'", "misc": "{'category': 'cafe', 'confidence': 0.4}"}
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_conf", contract, rows)
    
    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature("mock_conf", "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.7)
    
    assert verify_survival(memory_db, "out_conf", "valid"), "[REG-PLC-QUAL-01] Violation: Valid entity dropped."
    assert verify_elimination(memory_db, "out_conf", "low"), "[REG-PLC-QUAL-01] Violation: Low confidence entity survived."