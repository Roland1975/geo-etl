# tests/test_UI_QGIS_03_layer_routing.py
# VERSION ID: TUQ43
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_03_layer_routing(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-03] Layer Multiplexing (OGR URI).
    Ensures matrix workspaces no longer inject overlap subset filters in v0.43.
    """
    cell_hex = h3.latlng_to_cell(50.8, 4.3, 9) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 9)
    cell_int = int(cell_hex, 16)

    pq_path = tmp_path / "isochrones_auto_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_poi AS 
        SELECT 
            {cell_int}::BIGINT as origin_h3, 
            'auto' as costing, 
            15 as contour, 
            {cell_int}::BIGINT as h3_cell_res9,
            NULL::BIGINT as h3_cell_res10,
            ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') as isochrone_geom
    """)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    generator.generate_matrix_workspaces(tmp_path)
    
    qgs_file = tmp_path / "workspaces" / "coverage_matrix_audit.qgs"
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    maplayers = root.findall('.//maplayer')
    
    for layer in maplayers:
        subset_node = layer.find('subsetString')
        # We explicitly verify that the subsetString is empty or non-existent for matrix layers
        assert subset_node is None or not subset_node.text, "[UI-QGIS-03] Layer Routing Violation. Matrix layers should no longer contain overlap filters."