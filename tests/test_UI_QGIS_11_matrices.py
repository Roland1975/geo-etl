# tests/test_UI_QGIS_11_matrices.py
# VERSION ID: TUQ47
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def test_UI_QGIS_10_11_matrices_and_fs_audit(tmp_path: Path) -> None:
    """
    [UI-QGIS-10] Feature Store Audit.
    [UI-QGIS-11] Coverage Matrix Audit.
    Ensures that deterministic sampling (rand_seed:=42) is enforced to extract non-geometric
    matricial schemas into viewable QGIS workspaces without crashing the client interface.
    Strictly utilizes SSOT Mocks [GLOBAL-ARC-28].
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_11")
    
    try:
        # Mock Feature Store (Step 3) - Explicitly injecting res8 into filename and v0.47 schema
        pq_path_3 = tmp_path / "feature_store_res8_test.parquet"
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [{
            "h3_index": "622053393961615359::BIGINT",
            "h3_index_str": "'622053393961615359'",
            "places_ids": "['p1']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "mock_fs", contract_fs, rows_fs)
        conn.execute(f"COPY mock_fs TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        # Mock Coverage Matrix (Step 4 - Flattened Macro Schema)
        pq_path_4 = tmp_path / "isochrones_auto_test.parquet"
        contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
        rows_iso = [{
            "origin_h3": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "5",
            "h3_cell_res9": "622053393961615359::BIGINT",
            "isochrone_geom": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
        }]
        ContractMockBuilder.create_table(conn, "mock_rout", contract_iso, rows_iso)
        conn.execute(f"COPY mock_rout TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        # [v0.47] Injection explicite de sample_size=50 pour matcher les anciens noms de fichiers testés
        generator = QGISWorkspaceGenerator(conn, tmp_path, "test", ["auto"], [5], 8, sample_size=50)
        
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
        sample_mat_file = tmp_path / "workspaces" / "audit_matrix_sample50.parquet"
        assert sample_mat_file.exists(), "[UI-QGIS-11] Deterministic sample file missing."
        res_mat = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{sample_mat_file.as_posix()}')").fetchone()
        assert res_mat is not None and res_mat[0] == 1, "Coverage matrix sample count incorrect."
        
        # Inspect Base Layers in Matrix QGS
        qgs_mat = tmp_path / "workspaces" / "coverage_matrix_audit.qgs"
        tree = ET.parse(qgs_mat)
        root = tree.getroot()
        
        layers = root.findall('.//maplayer')
        assert len(layers) >= 1, "[UI-QGIS-11] Expected Data layers in Workspace."
        
        coverage_found = False
        for l in layers:
            name_node = l.find('layername')
            if name_node is not None and name_node.text == "Coverage Cells":
                coverage_found = True
                
        assert coverage_found, "[UI-QGIS-11] Coverage Cells styling logic missing from QGIS workspace."

    finally:
        conn.close()