# tests/test_step_99.py
# VERSION ID: TS931

import os
import duckdb
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from steps.step_99 import run_step_99
from steps.step_99_spatial import audit_step_3, audit_step_4
from config.settings import StrictConfig

@patch("steps.step_99.generate_qa_portal")
@patch("steps.step_99.run_exploration_audit")
@patch("steps.step_99.run_spatial_analytics_audit")
@patch("steps.step_99.run_semantic_matrix_audit")
@patch("steps.step_99.get_duckdb_connection")
def test_step99_execution(mock_get_conn: MagicMock, mock_semantic: MagicMock, mock_spatial: MagicMock, mock_exploration: MagicMock, mock_portal: MagicMock) -> None:
    """
    [REG-QA-01] Validates the general orchestration and dynamic gating of the Step 99 process.
    """
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    
    config = StrictConfig()
    config["step_99.enabled"] = True
    config["step_99.run_semantic_matrix"] = True
    config["step_99.run_spatial_analytics"] = True
    config["step_99.run_exploration_queries"] = True
    
    run_dir = Path("fake_base") / "data" / "runs" / "ISO_test"
    
    run_step_99(config, run_dir)
    
    expected_base_dir = Path("fake_base")
    
    mock_get_conn.assert_called_once()
    mock_semantic.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_spatial.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_exploration.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_portal.assert_called_once_with("ISO_test", expected_base_dir)
    mock_conn.close.assert_called_once()


def test_spatial_audit_sql_resilience(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Validates the raw SQL queries executed within the spatial audit.
    Generates actual dummy GeoParquet files to ensure the SQL schema matches the files
    (e.g., verifying 'geometry' and 'h3_res8' columns exist, preventing BinderExceptions).
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    run_name = "ISO_test_audit"
    base_dir = tmp_path
    run_dir = base_dir / "data" / "runs" / run_name
    
    step3_dir = run_dir / "step_3"
    step4_dir = run_dir / "step_4"
    step3_dir.mkdir(parents=True, exist_ok=True)
    step4_dir.mkdir(parents=True, exist_ok=True)
    
    # 1. MOCKING STEP 3 PARQUET (Fragmented geometries with macro H3 array)
    step3_file = step3_dir / "base_infrastructure_uccle_churchill_clipped.parquet"
    conn.execute(f"""
        COPY (
            SELECT 
                'id1' AS id, 
                ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS geometry,
                [888111, 888222]::BIGINT[] AS h3_res8
            UNION ALL
            SELECT 
                'id1' AS id, 
                ST_GeomFromText('POLYGON((1 1, 1 2, 2 2, 2 1, 1 1))') AS geometry,
                [888333]::BIGINT[] AS h3_res8
        ) TO '{step3_file.as_posix()}' (FORMAT PARQUET);
    """)
    
    # 2. MOCKING STEP 4 PARQUET (Isochrones generation output)
    step4_file = step4_dir / "isochrones_auto_uccle_churchill.parquet"
    conn.execute(f"""
        COPY (
            SELECT 
                'id1' AS id, 
                'auto' AS costing,
                5 AS contour,
                ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))') AS isochrone_geom
        ) TO '{step4_file.as_posix()}' (FORMAT PARQUET);
    """)
    
    # 3. TEST STEP 3 AUDIT (Ensuring no BinderExceptions occur on column resolution)
    try:
        res_step3 = audit_step_3(run_name, base_dir, conn)
        assert step3_file.name in res_step3, "Audit failed to register the Step 3 parquet file."
        assert res_step3[step3_file.name]["total_fragments"] == 2
        assert res_step3[step3_file.name]["unique_ids"] == 1
        assert res_step3[step3_file.name]["explosion_factor"] == 2.0
    except Exception as e:
        pytest.fail(f"[TOOL-AUDIT-05] Step 3 Audit failed SQL evaluation. Caught: {e}")
        
    # 4. TEST STEP 4 AUDIT (Ensuring metrics and aggregations resolve correctly)
    try:
        res_step4 = audit_step_4(run_name, base_dir, conn)
        assert len(res_step4["matrix"]) == 1, "Audit failed to process the Step 4 routing matrix."
        assert res_step4["matrix"][0]["costing"] == "auto"
        assert res_step4["matrix"][0]["contour"] == 5
    except Exception as e:
        pytest.fail(f"[TOOL-AUDIT-05] Step 4 Audit failed SQL evaluation. Caught: {e}")
        
    conn.close()