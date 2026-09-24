# tests/test_UI_QGIS_02_spatial_tree.py
# VERSION ID: TUQ36
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_02_spatial_tree(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-02] Spatial Tree mapping.
    Ensures XML folders are grouped correctly (by Macro, Mode and Contour).
    """
    cell_hex = h3.latlng_to_cell(50.8, 4.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 8)
    cell_int = int(cell_hex, 16)

    pq_path = tmp_path / "isochrones_auto_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_poi AS 
        SELECT 'p1' AS id, 'places' AS theme, 'place' AS type, 'auto' AS costing, 15 AS contour, {cell_int}::BIGINT AS h3_macro, '{cell_int}' AS h3_macro_str, ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS isochrone_geom
    """)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    generator.generate_routing_workspaces(tmp_path)
    
    qgs_file = list((tmp_path / "workspaces" / "details" / "axis_routing").glob("*.qgs"))[0]
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    auto_group = root.find('.//layer-tree-group[@name="Auto"]')
    assert auto_group is not None, "[UI-QGIS-02] Spatial Tree Violation. 'Auto' mode group missing."
    
    contour_group = auto_group.find('layer-tree-group')
    assert contour_group is not None, "[UI-QGIS-02] Spatial Tree Violation. Contour group missing."
    assert contour_group.get('name') == "15 min", "[UI-QGIS-02] Spatial Tree Violation. Expected '15 min' group."