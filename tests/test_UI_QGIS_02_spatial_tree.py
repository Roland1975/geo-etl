# tests/test_UI_QGIS_02_spatial_tree.py
# VERSION ID: TUQ02
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from core.qgis_generator import QGISWorkspaceGenerator

def test_UI_QGIS_02_spatial_tree(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-02] Spatial Tree mapping.
    Ensures XML folders are grouped by theme, type, and semantic subtype.
    """
    memory_db.execute("CREATE TEMP TABLE mock_poi AS SELECT 'p1' AS id, 'places' AS theme, 'place' AS type, [888]::BIGINT[] AS h3_res8, {'class': 'cafe'} AS misc")
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=Path("data/runs/step_4"), toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    
    generator.generate_workspaces("mock_poi", tmp_path)
    tree = ET.parse(tmp_path / "workspace_h3_res8_888.qgs")
    root = tree.getroot()
    
    group1 = root.find('layer-tree-group')
    assert group1 is not None
    
    theme_group = group1.find('layer-tree-group')
    assert theme_group is not None
    assert theme_group.get('name') == "places_place_cafe", "[UI-QGIS-02] Spatial Tree Violation."