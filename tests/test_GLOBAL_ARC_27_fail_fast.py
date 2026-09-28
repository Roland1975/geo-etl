# tests/test_GLOBAL_ARC_27_fail_fast.py
# VERSION ID: TST43
import duckdb
import pytest
import requests
from pathlib import Path
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

@patch('requests.Session.post')
def test_GLOBAL_ARC_27_fail_fast_routing(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling (Fail-Fast).
    Validates that network interruptions are explicitly bubbled up.
    """
    mock_post.side_effect = requests.exceptions.ConnectionError("API Down")
    
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    rows = [{
        "id": "'1'",
        "theme": "'transportation'",
        "type": "'segment'",
        "h3_res8": "[613046197090779135]::BIGINT[]",
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(148000 169000, 148050 169050)'))",
        "misc": "{'class': 'primary'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_rout", contract, rows)
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    with pytest.raises(duckdb.InvalidInputException, match=r"API Down"):
        processor.process_isochrones("mock_rout", "out_fail", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})

@patch("core.qgis_workspaces.QGISWorkspaceGenerator._generate_h3_grid")
def test_GLOBAL_ARC_27_fail_fast_qgis_generator(mock_grid: MagicMock, memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling (Fail-Fast).
    Validates that schema drifts (BinderException) in QGIS generation bubble up immediately.
    """
    generator = QGISWorkspaceGenerator(memory_db, tmp_path, "test", [], [], 8)
    
    # 1. Audit Generator (needs any parquet file)
    pq_audit = tmp_path / "bad_schema.parquet"
    memory_db.execute(f"COPY (SELECT 1 AS id) TO '{pq_audit.as_posix()}' (FORMAT PARQUET)")
    
    # 2. Feature Store Generator (needs feature_store_res8_*.parquet to pass the glob filter)
    pq_fs = tmp_path / "feature_store_res8_bad_schema.parquet"
    memory_db.execute(f"COPY (SELECT 1 AS id) TO '{pq_fs.as_posix()}' (FORMAT PARQUET)")
    
    # 3. Matrix Generator (needs isochrones_*.parquet to pass the glob filter)
    pq_mat = tmp_path / "isochrones_bad_schema.parquet"
    memory_db.execute(f"COPY (SELECT 1 AS id) TO '{pq_mat.as_posix()}' (FORMAT PARQUET)")
    
    with pytest.raises(duckdb.BinderException):
        generator.generate_audit_workspaces(tmp_path, "step_1")
        
    with pytest.raises(duckdb.BinderException):
        generator.generate_feature_store_workspaces(tmp_path, "step_3")
        
    with pytest.raises(duckdb.BinderException):
        generator.generate_matrix_workspaces(tmp_path)