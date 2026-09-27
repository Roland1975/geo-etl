# tests/test_UI_QGIS_03_layer_routing.py
# VERSION ID: TUQ39
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_03_layer_routing(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-03] Layer Multiplexing (OGR URI).
    Ensures subsetString correctly targets the overlap fields in v0.38 matrix rendering.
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
    
    # Correction : Cible le nom de fichier généré dynamiquement avec la résolution (res8)
    qgs_file = tmp_path / "workspaces" / "coverage_matrix_audit_res8.qgs"
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    maplayers = root.findall('.//maplayer')
    expected_subset_core = "\"overlap\" = 0"
    expected_subset_fringe = "\"overlap\" = 1"
    
    core_found = False
    fringe_found = False
    
    for layer in maplayers:
        subset_node = layer.find('subsetString')
        if subset_node is not None and subset_node.text is not None:
            if expected_subset_core in subset_node.text:
                core_found = True
            if expected_subset_fringe in subset_node.text:
                fringe_found = True

    assert core_found and fringe_found, "[UI-QGIS-03] Layer Routing Violation. Incorrect SQL injection for overlap styling."