# tests/test_UI_QGIS_11_matrices.py
# VERSION ID: TUQ39
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config

def test_UI_QGIS_10_11_matrices_and_fs_audit(tmp_path: Path) -> None:
    """
    [UI-QGIS-10] Feature Store Audit.
    [UI-QGIS-11] Coverage Matrix Audit.
    Ensures that deterministic sampling (rand_seed:=42) is enforced to extract non-geometric
    matricial schemas into viewable QGIS workspaces without crashing the client interface.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_11")
    
    try:
        # Mock Feature Store (Step 3) - Explicitly injecting res8 into filename and v0.39 schema
        pq_path_3 = tmp_path / "feature_store_res8_test.parquet"
        conn.execute(f"""
            CREATE TABLE mock_fs AS 
            SELECT 
                622053393961615359::BIGINT as h3_index, 
                '622053393961615359'::VARCHAR as h3_index_str, 
                ['p1']::VARCHAR[] as places_ids, 
                []::VARCHAR[] as buildings_ids,
                []::VARCHAR[] as transportation_segment_ids,
                []::VARCHAR[] as transportation_connector_ids,
                []::VARCHAR[] as addresses_ids,
                []::VARCHAR[] as infrastructure_ids,
                []::VARCHAR[] as water_ids,
                []::VARCHAR[] as land_use_ids
        """)
        conn.execute(f"COPY mock_fs TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        # Mock Coverage Matrix (Step 4)
        pq_path_4 = tmp_path / "isochrones_auto_test.parquet"
        conn.execute(f"""
            CREATE TABLE mock_rout AS 
            SELECT 
                622053393961615359::BIGINT as origin_h3, 
                'auto' as costing, 
                5 as contour, 
                {{'cells': [622053393961615359]::BIGINT[], 'overlap': [1]::TINYINT[]}} as coverage_res8,
                ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') as isochrone_geom
        """)
        conn.execute(f"COPY mock_rout TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        generator = QGISWorkspaceGenerator(conn, tmp_path, "test", ["auto"], [5], 8)
        
        # Execute UI generation
        count_fs = generator.generate_feature_store_workspaces(tmp_path, "step_3")
        count_mat = generator.generate_matrix_workspaces(tmp_path)
        
        assert count_fs == 1, "[UI-QGIS-10] Feature Store workspace generation failed."
        assert count_mat == 1, "[UI-QGIS-11] Coverage Matrix workspace generation failed."
        
        # Verify Sample Parquet Physical File (Feature Store)
        sample_fs_file = tmp_path / "workspaces" / "audit_feature_store_sample50_res8.parquet"
        assert sample_fs_file.exists(), "[UI-QGIS-10] Deterministic sample file missing."
        res_fs = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{sample_fs_file.as_posix()}')").fetchone()
        assert res_fs is not None and res_fs[0] == 1, "Feature store sample count incorrect."
        
        # Verify Sample Parquet Physical File (Coverage Matrix)
        sample_mat_file = tmp_path / "workspaces" / "audit_matrix_sample50_res8.parquet"
        assert sample_mat_file.exists(), "[UI-QGIS-11] Deterministic sample file missing."
        res_mat = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{sample_mat_file.as_posix()}')").fetchone()
        assert res_mat is not None and res_mat[0] == 1, "Coverage matrix sample count incorrect."
        
        # Inspect Overlap UI Styling in Matrix QGS
        qgs_mat = tmp_path / "workspaces" / "coverage_matrix_audit_res8.qgs"
        tree = ET.parse(qgs_mat)
        root = tree.getroot()
        
        layers = root.findall('.//maplayer')
        assert len(layers) >= 2, "[UI-QGIS-11] Expected Core (0) and Fringe (1) Overlap layers."
        
        core_found = False
        fringe_found = False
        for l in layers:
            subset = l.find('subsetString')
            if subset is not None and subset.text:
                if '"overlap" = 0' in subset.text: core_found = True
                if '"overlap" = 1' in subset.text: fringe_found = True
                
        assert core_found and fringe_found, "[UI-QGIS-11] Overlap styling logic missing from QGIS workspace."

    finally:
        conn.close()