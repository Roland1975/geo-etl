# tests/test_GLOBAL_ARC_27_fail_fast.py
# VERSION ID: TGA38
import duckdb
import pytest
import requests
from pathlib import Path
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.qgis_workspaces import QGISWorkspaceGenerator

@patch('requests.Session.post')
def test_GLOBAL_ARC_27_fail_fast_routing(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling (Fail-Fast).
    Validates that network interruptions are explicitly bubbled up.
    """
    mock_post.side_effect = requests.exceptions.ConnectionError("API Down")
    memory_db.execute("CREATE TEMP TABLE mock_rout AS SELECT '1' AS id, 't' as theme, 't' as type, [613046197090779135]::BIGINT[] as h3_res8, ST_Multi(ST_GeomFromText('POINT(148 169)')) AS geometry")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    with pytest.raises(duckdb.InvalidInputException, match=r"API Down"):
        processor.process_isochrones("mock_rout", "out_fail", "auto", [5])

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
    
    # 2. Fragmentation Generator (needs *_clipped.parquet to pass the glob filter)
    pq_frag = tmp_path / "bad_schema_clipped.parquet"
    memory_db.execute(f"COPY (SELECT 1 AS id) TO '{pq_frag.as_posix()}' (FORMAT PARQUET)")
    
    # 3. Routing Generator (needs isochrones_*.parquet to pass the glob filter)
    pq_rout = tmp_path / "isochrones_bad_schema.parquet"
    memory_db.execute(f"COPY (SELECT 1 AS id) TO '{pq_rout.as_posix()}' (FORMAT PARQUET)")
    
    with pytest.raises(duckdb.BinderException):
        generator.generate_audit_workspaces(tmp_path, "step_1")
        
    with pytest.raises(duckdb.BinderException):
        generator.generate_fragmentation_workspaces(tmp_path)
        
    with pytest.raises(duckdb.BinderException):
        generator.generate_routing_workspaces(tmp_path)