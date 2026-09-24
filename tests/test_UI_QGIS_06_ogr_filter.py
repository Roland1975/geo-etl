# tests/test_UI_QGIS_06_ogr_filter.py
# VERSION ID: TST37
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.qgis_builder import QGISBuilder
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config

def test_UI_QGIS_06_ogr_array_cast_hack(tmp_path: Path) -> None:
    """
    [UI-QGIS-06] Verifies the native String casting fallback for OGR Array filtering 
    is properly injected into the QGIS subsetString, replacing the failed CAST() hack.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_06")
    
    try:
        generator = QGISWorkspaceGenerator(conn, tmp_path, "uccle", [], [], 10)
        generator.current_out_dir = tmp_path
        
        qgis, projectlayers, root_group = QGISBuilder.create_minimal_qgis_tree()
        dummy_parquet = tmp_path / "places_place_uccle.parquet"
        dummy_parquet.touch()
        
        # Georeferenced on Uccle, Brussels
        cell_hex = h3.latlng_to_cell(50.8, 4.3, 10) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 10)
        h3_val = int(cell_hex, 16)
        
        # The new native string matching expectation
        subset_str = f"\"h3_res10_str\" LIKE '%{h3_val}%'"
        
        # FIXED: Injected tmp_path (Path) and 10 (int) to match the new Builder signature
        QGISBuilder.add_layer(projectlayers, root_group, "Test Layer", dummy_parquet, subset_str, tmp_path, 10, "Geometry", "feature")
        
        layer = projectlayers.find('maplayer')
        assert layer is not None, "[UI-QGIS-06] Maplayer not appended to tree."
        
        subset_node = layer.find('subsetString')
        assert subset_node is not None, "[UI-QGIS-06] subsetString node is missing."
        assert subset_node.text is not None, "[UI-QGIS-06] subsetString text is missing."
        assert subset_str in subset_node.text, f"[UI-QGIS-06] OGR filter hack missing or malformed. Expected {subset_str}."
        
        datasource_node = layer.find('datasource')
        assert datasource_node is not None, "[UI-QGIS-06] datasource node is missing."
        datasource = datasource_node.text
        assert datasource is not None, "[UI-QGIS-06] datasource text is missing."
        assert "subset=" in datasource, "[UI-QGIS-06] subset parameters missing from OGR datasource URI."
        
    finally:
        conn.close()