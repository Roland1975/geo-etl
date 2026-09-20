# tests/test_UI_QGIS_03_layer_routing.py
# VERSION ID: TUQ03
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from core.qgis_generator import QGISWorkspaceGenerator

def test_UI_QGIS_03_layer_routing(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-03] Layer Multiplexing (OGR URI).
    Ensures subsetString correctly targets the POI ID and contour via SQL injection.
    """
    memory_db.execute("CREATE TEMP TABLE mock_poi AS SELECT 'p1' AS id, 'places' AS theme, 'place' AS type, [888]::BIGINT[] AS h3_res8, {'class': 'cafe'} AS misc")
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=Path("data/runs/step_4"), toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    
    generator.generate_workspaces("mock_poi", tmp_path)
    tree = ET.parse(tmp_path / "workspace_h3_res8_888.qgs")
    root = tree.getroot()
    
    projectlayers = root.find('projectlayers')
    assert projectlayers is not None
    
    maplayer = projectlayers.find('maplayer')
    assert maplayer is not None
    
    datasource = maplayer.find('datasource')
    assert datasource is not None
    assert datasource.text is not None
    
    assert "subset=\"id\" = 'p1' AND \"contour\" = 15" in datasource.text, "[UI-QGIS-03] Layer Routing Violation."