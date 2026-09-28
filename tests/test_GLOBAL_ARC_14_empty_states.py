# tests/test_GLOBAL_ARC_14_empty_states.py
# VERSION ID: TST46
import duckdb
import pytest
from core.logic_step_3 import Step3Processor
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience.
    Ensures gracefully bypassing empty tables while maintaining contract schemas.
    Strictly enforces [GLOBAL-ARC-28] by generating the empty mock via ContractMockBuilder
    to guarantee absolute physical schema compliance before evaluation.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    
    # ContractMockBuilder strictly refuses to generate 0-row tables to prevent accidents.
    # We generate a 1-row compliant table, injecting the exact struct key expected by Step 4,
    # then clone its schema into a strict 0-row empty state.
    rows = [{"id": "'dummy'", "misc": "{'class': 'primary'}"}]
    ContractMockBuilder.create_table(memory_db, "mock_populated", contract, rows)
    memory_db.execute("CREATE TEMP TABLE mock_empty AS SELECT * FROM mock_populated WHERE 1=0")
    
    # Step 3 Test (Feature Store)
    processor3 = Step3Processor(memory_db)
    processor3.process_feature_store(["mock_empty"], "out_empty_3", 8)
    
    # Step 4 Test (Coverage Matrix)
    processor4 = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    processor4.process_isochrones("mock_empty", "out_empty_4", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})
    
    res3 = memory_db.execute("SELECT COUNT(*) FROM out_empty_3").fetchone()
    count3 = res3[0] if res3 else 0
    
    res4 = memory_db.execute("SELECT COUNT(*) FROM out_empty_4").fetchone()
    count4 = res4[0] if res4 else 0
    
    assert count3 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 3."
    assert count4 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 4."