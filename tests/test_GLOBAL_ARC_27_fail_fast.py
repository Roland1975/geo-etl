# tests/test_GLOBAL_ARC_27_fail_fast.py
# VERSION ID: 13
import duckdb
import pytest
from pathlib import Path
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config

def test_GLOBAL_ARC_14_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience.
    Ensures gracefully bypassing empty tables while maintaining contract schemas perfectly.
    """
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    ContractMockBuilder.create_table(memory_db, "mock_empty", contract, rows=[])
    
    processor3 = FeatureStoreProcessor(memory_db)
    processor3.process_feature_store(["mock_empty"], "out_empty_3", 10)
    
    contract_22 = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
    ContractMockBuilder.create_table(memory_db, "mock_empty_origins", contract_22, rows=[])
    
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    processor4 = ValhallaRoutingProcessor(memory_db, config=config_mock)
    processor4.process_isochrones("mock_empty_origins", "out_empty_4", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})
    
    res3 = memory_db.execute("SELECT COUNT(*) FROM out_empty_3").fetchone()
    count3 = res3[0] if res3 else 0
    
    res4 = memory_db.execute("SELECT COUNT(*) FROM out_empty_4").fetchone()
    count4 = res4[0] if res4 else 0
    
    assert count3 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 3."
    assert count4 == 0, "[GLOBAL-ARC-14] Empty State Violation for Step 4."

def test_GLOBAL_ARC_36_zero_trust_missing_column(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    ContractMockBuilder.create_table(memory_db, "mock_missing", contract, rows=[])
    
    memory_db.execute("ALTER TABLE mock_missing DROP COLUMN misc")
    
    pq_path = tmp_path / "corrupted_missing.parquet"
    memory_db.execute(f"COPY mock_missing TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    with pytest.raises(ValueError, match=r"Contract Violation: Missing mandatory column 'misc'"):
        ParquetContractValidator.validate_file(memory_db, pq_path, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]")

def test_GLOBAL_ARC_36_zero_trust_wrong_native_type(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    contract = ParquetContractValidator.get_metrics_schema_contract()
    ContractMockBuilder.create_table(memory_db, "mock_native", contract, rows=[{}])
    
    memory_db.execute("ALTER TABLE mock_native ALTER accessible_places_count TYPE VARCHAR")
    
    pq_path = tmp_path / "corrupted_native.parquet"
    memory_db.execute(f"COPY mock_native TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    with pytest.raises(TypeError, match=r"Type mismatch for 'accessible_places_count'. Expected INTEGER, got VARCHAR"):
        ParquetContractValidator.validate_file(memory_db, pq_path, contract, require_misc=False, rule_tag="[REG-METRICS-01]")

def test_GLOBAL_ARC_36_zero_trust_wrong_complex_type(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    contract = ParquetContractValidator.get_node_schema_contract()
    ContractMockBuilder.create_table(memory_db, "mock_complex", contract, rows=[{}])
    
    memory_db.execute("ALTER TABLE mock_complex ALTER entity_id TYPE BIGINT")
    
    pq_path = tmp_path / "corrupted_complex.parquet"
    memory_db.execute(f"COPY mock_complex TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    with pytest.raises(TypeError, match=r"Type mismatch for 'entity_id'. Expected VARCHAR, got BIGINT"):
        ParquetContractValidator.validate_file(memory_db, pq_path, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]")