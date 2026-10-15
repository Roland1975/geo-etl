# tests/global_arc/test_GLOBAL_ARC_38_empty_parquet.py
# VERSION ID: 02
import duckdb
import pytest
from pathlib import Path
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_38_empty_parquet_metadata_resilience(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-38] GeoParquet Empty State Metadata Resilience.
    Ensures that DuckDB's known limitation (dropping GeoParquet metadata on 0-row tables)
    is gracefully caught and tolerated by the ParquetContractValidator.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    
    # 1. Create a strictly 0-row table mapped to the SSOT
    ContractMockBuilder.create_table(memory_db, "mock_empty_geo", contract, rows=[])
    
    pq_path = tmp_path / "empty_geo.parquet"
    memory_db.execute(f"COPY mock_empty_geo TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    # This will natively read back the geometry column as BLOB due to DuckDB's exporter behavior.
    # It must NOT raise a TypeError thanks to [GLOBAL-ARC-38] bypassing logic.
    assert ParquetContractValidator.validate_file(memory_db, pq_path, contract, require_misc=False) is True

def test_GLOBAL_ARC_38_reject_blob_on_populated_tables(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-38] Negative verification.
    Ensures that the bypass logic strictly refuses to tolerate BLOB if the file has 1 or more rows.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    
    # 1. Create a 1-row table but explicitly ruin the geometry type BEFORE export
    # ContractMockBuilder uses geometry::GEOMETRY natively, so we create it via mock, then alter.
    ContractMockBuilder.create_table(memory_db, "mock_ruined", contract, rows=[{}])
    
    # Ruin the type
    memory_db.execute("ALTER TABLE mock_ruined ALTER geometry TYPE BLOB")
    
    pq_path = tmp_path / "ruined_geo.parquet"
    memory_db.execute(f"COPY mock_ruined TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    # Since the row count is > 0, the bypass MUST NOT trigger and it should fail violently.
    with pytest.raises(TypeError, match=r"\[REG-H3-SCH-X\] Type mismatch for 'geometry'. Expected GEOMETRY, got BLOB"):
        ParquetContractValidator.validate_file(memory_db, pq_path, contract, require_misc=False, rule_tag="[REG-H3-SCH-X]")