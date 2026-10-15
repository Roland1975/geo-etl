# tests/tool/test_TOOL_AUDIT_00_continuous.py
# VERSION ID: 04
import duckdb
import pytest
from pathlib import Path

from steps.utils_audit import generate_txt_audit_step, export_step_audit_yaml
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder

def test_TOOL_AUDIT_00_txt_dynamic_geometry_exclusion(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-00] Continuous TXT Audit.
    Validates that the TXT generation successfully excludes GEOMETRY columns
    dynamically, preventing terminal IO saturation.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    run_name = "test_audit_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    
    pq_path = run_dir / "step_1_mock_data.parquet"
    
    # 1. Generate Mock Data with a GEOMETRY and BLOB column to test dynamic exclusion
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [{
        "id": "'uuid_val_123'",
        "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "theme": "'places'",
        "type": "'place'",
        "version": "1",
        "h3_res8": "[123456789]::BIGINT[]",
        "misc": "{'category': 'test'}"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_table", contract, rows)
    
    # Explicitly inject a BLOB column to ensure both spatial types are caught by the dynamic DESCRIBE logic
    memory_db.execute("ALTER TABLE mock_table ADD COLUMN blob_col BLOB")
    memory_db.execute("UPDATE mock_table SET blob_col = '\\xAA\\xBB\\xCC'::BLOB")
    
    memory_db.execute(f"COPY mock_table TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    # 2. Execute TXT Audit (using a DAG alias name)
    txt_path = generate_txt_audit_step(run_name, tmp_path, memory_db, [pq_path], step_id="alias_10__build_entity_store")
    
    # 3. Assertions
    assert txt_path.exists(), "[TOOL-AUDIT-00] TXT Audit file was not created."
    
    content = txt_path.read_text(encoding="utf-8")
    
    # Expected Header has changed to use the alias name
    assert "=== GEO ETL AUDIT REPORT (alias_10__build_entity_store) ===" in content, "Missing Audit Header."
    assert "uuid_val_123" in content, "Standard textual data was not printed in the sample preview."
    
    # Data Preview should NOT contain the geometry or blob representations in the actual row data
    # Check the "DATA PREVIEW" section explicitly
    preview_section = content.split("--- 🎲 DATA PREVIEW (2 Random Rows) ---")[1]
    
    assert "geometry" not in preview_section.split("\n")[1], "[TOOL-AUDIT-00] Dynamic Exclusion Failed: 'geometry' column header is present in the data preview."
    assert "blob_col" not in preview_section.split("\n")[1], "[TOOL-AUDIT-00] Dynamic Exclusion Failed: 'blob_col' column header is present in the data preview."

def test_TOOL_AUDIT_00_yaml_generation_resilience(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-00] Continuous YAML Audit.
    Validates that the export_step_audit_yaml function gracefully handles empty
    parquet file lists and executes correctly.
    """
    run_name = "test_audit_run_2"
    run_dir = tmp_path / "data" / "runs" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    config = get_mock_config()
    
    # Inject QA Role config exactly as requested by [GLOBAL-ARC-25] strict lookup
    config["alias_10__build_entity_store.qa_role"] = "spatial_indexing"
    
    # It should create an empty dict YAML and not crash
    yaml_path = export_step_audit_yaml(config, run_dir, "alias_10__build_entity_store", [])
    
    assert yaml_path.exists(), "[TOOL-AUDIT-00] YAML Audit file was not created."
    content = yaml_path.read_text(encoding="utf-8")
    assert content.strip() == "{}", "Empty file list should result in an empty YAML dictionary '{}'."