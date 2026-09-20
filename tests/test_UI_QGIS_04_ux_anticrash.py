# tests/test_UI_QGIS_04_ux_anticrash.py
# VERSION ID: TUQ04
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from core.qgis_generator import QGISWorkspaceGenerator

def test_UI_QGIS_04_ux_anticrash(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-04] UX Anti-Crash.
    Ensures all QGIS layers default to unchecked to prevent rendering UI freezes on massive loads.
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
    assert theme_group.get('expanded') == "0" and theme_group.get('checked') == "Qt::Unchecked", "[UI-QGIS-04] UX Anti-Crash Violation on Groups."
    
    poi_group = theme_group.find('layer-tree-group')
    assert poi_group is not None
    
    layer = poi_group.find('layer-tree-layer')
    assert layer is not None
    assert layer.get('expanded') == "0" and layer.get('checked') == "Qt::Unchecked", "[UI-QGIS-04] UX Anti-Crash Violation on Layers."