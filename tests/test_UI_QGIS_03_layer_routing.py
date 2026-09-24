# tests/test_UI_QGIS_03_layer_routing.py
# VERSION ID: TUQ37
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_03_layer_routing(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-03] Layer Multiplexing (OGR URI).
    Ensures subsetString correctly targets the h3_macro_str and contour within the Set Cover routing context.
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
    
    maplayers = root.findall('.//maplayer')
    expected_subset = f"\"h3_macro_str\" = '{cell_int}' AND \"contour\" = 15"
    subset_found = False
    
    for layer in maplayers:
        subset_node = layer.find('subsetString')
        if subset_node is not None and subset_node.text is not None:
            if expected_subset in subset_node.text:
                subset_found = True
                break

    assert subset_found, "[UI-QGIS-03] Layer Routing Violation. Incorrect SQL injection via h3_macro_str."