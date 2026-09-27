# tests/test_UI_QGIS_02_spatial_tree.py
# VERSION ID: TST39
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_02_spatial_tree(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-02] Spatial Tree mapping (Matrix v0.38).
    Ensures XML folders are grouped correctly for Coverage Matrix Overlap (Core vs Fringe).
    """
    cell_hex = h3.latlng_to_cell(50.8, 4.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 8)
    cell_int = int(cell_hex, 16)

    pq_path = tmp_path / "isochrones_auto_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_poi AS 
        SELECT 
            {cell_int}::BIGINT as origin_h3, 
            'auto' as costing, 
            15 as contour, 
            {{'cells': [{cell_int}]::BIGINT[], 'overlap': [0]::TINYINT[]}} as coverage_res8,
            ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') as isochrone_geom
    """)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    generator.generate_matrix_workspaces(tmp_path)
    
    qgs_file = tmp_path / "workspaces" / "coverage_matrix_audit_res8.qgs"
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    matrix_group = root.find('.//layer-tree-group[@name="Coverage Matrix Audit (Res 8 - Sample 50 Origins)"]')
    assert matrix_group is not None, "[UI-QGIS-02] Spatial Tree Violation. Matrix group missing."
    
    core_layer = matrix_group.find('.//layer-tree-layer[@name="Coverage Core (Overlap 0)"]')
    fringe_layer = matrix_group.find('.//layer-tree-layer[@name="Coverage Fringe (Overlap 1)"]')
    
    assert core_layer is not None, "[UI-QGIS-02] Spatial Tree Violation. Core layer missing."
    assert fringe_layer is not None, "[UI-QGIS-02] Spatial Tree Violation. Fringe layer missing."