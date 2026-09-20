# tests/test_qgis_generator.py
# VERSION ID: TQG31
import duckdb
import pytest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Generator
from core.qgis_generator import QGISWorkspaceGenerator

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    conn = duckdb.connect(':memory:')
    yield conn
    conn.close()

def create_mock_step2_places(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_step2_places"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'poi_1' AS id, 'places' AS theme, 'place' AS type, [888111]::BIGINT[] AS h3_res8, {{'categories': {{'primary': 'restaurant'}}}} AS misc
        UNION ALL
        SELECT 'poi_2' AS id, 'places' AS theme, 'place' AS type, [888111]::BIGINT[] AS h3_res8, {{'class': 'cafe'}} AS misc
        UNION ALL
        SELECT 'poi_3' AS id, 'places' AS theme, 'place' AS type, [888222]::BIGINT[] AS h3_res8, {{'__empty': true}} AS misc
    """)
    return table_name

def test_qgis_distributed_generation(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    source_table = create_mock_step2_places(memory_db)
    out_dir = tmp_path
    generator = QGISWorkspaceGenerator(
        memory_db, 
        step4_dir=Path("data/runs/step_4"), 
        toi_name="uccle_churchill", 
        costing_models=["auto"], 
        contours=[5, 10, 15], 
        h3_resolution=8
    )
    
    count = generator.generate_workspaces(source_table, out_dir)
    files = [f.name for f in out_dir.iterdir()]
    
    assert count == 2, "[UI-QGIS-01] H3 Distribution Violation."
    assert len(files) == 2, "[UI-QGIS-01] H3 Distribution Violation."
    assert "workspace_h3_res8_888111.qgs" in files, "[UI-QGIS-01] H3 Distribution Violation."
    assert "workspace_h3_res8_888222.qgs" in files, "[UI-QGIS-01] H3 Distribution Violation."

def test_qgis_spatial_tree_and_anticrash(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    source_table = create_mock_step2_places(memory_db)
    out_dir = tmp_path
    generator = QGISWorkspaceGenerator(
        memory_db, 
        step4_dir=Path("data/runs/step_4"), 
        toi_name="uccle_churchill", 
        costing_models=["auto"], 
        contours=[5, 10, 15], 
        h3_resolution=8
    )
    generator.generate_workspaces(source_table, out_dir)
    
    tree = ET.parse(out_dir / "workspace_h3_res8_888222.qgs")
    root = tree.getroot()
    
    main_group = root.find('layer-tree-group')
    assert main_group is not None
    theme_group = main_group.find('layer-tree-group')
    assert theme_group is not None
    
    assert theme_group.get('name') == "places_place_unknown", "[UI-QGIS-02] Spatial Tree Violation."
    assert theme_group.get('expanded') == "0" and theme_group.get('checked') == "Qt::Unchecked", "[UI-QGIS-04] UX Anti-Crash Violation."
    
    poi_group = theme_group.find('layer-tree-group')
    assert poi_group is not None and poi_group.get('name') == "POI: poi_3", "[UI-QGIS-02] Spatial Tree Violation."
    
    layers = poi_group.findall('layer-tree-layer')
    assert len(layers) == 3, "[UI-QGIS-03] Layer Granularity Violation."

def test_qgis_multiplexing_and_query_builder(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    source_table = create_mock_step2_places(memory_db)
    out_dir = tmp_path
    step4_dir = Path("data/runs/step_4")
    generator = QGISWorkspaceGenerator(
        memory_db, 
        step4_dir=step4_dir, 
        toi_name="uccle_churchill", 
        costing_models=["auto"], 
        contours=[15], 
        h3_resolution=8
    )
    generator.generate_workspaces(source_table, out_dir)
    
    tree = ET.parse(out_dir / "workspace_h3_res8_888222.qgs")
    root = tree.getroot()
    
    projectlayers = root.find('projectlayers')
    assert projectlayers is not None
    maplayer = projectlayers.find('maplayer')
    
    assert maplayer is not None, "[UI-QGIS-03] Multiplexing Violation."

    srs = maplayer.find('srs')
    assert srs is not None, "[GLOBAL-ARC-10] CRS Missing Violation."
    spatialrefsys = srs.find('spatialrefsys')
    assert spatialrefsys is not None
    authid = spatialrefsys.find('authid')
    assert authid is not None and authid.text == "EPSG:3812", "[GLOBAL-ARC-10] CRS Contract Violation."

    datasource = maplayer.find('datasource')
    assert datasource is not None
    expected_target = step4_dir / "isochrones_auto_uccle_churchill.parquet"
    import os
    expected_path = os.path.relpath(str(expected_target), str(out_dir)).replace('\\', '/')
    expected_ogr_uri = f"{expected_path}|subset=\"id\" = 'poi_3' AND \"contour\" = 15"
    
    assert datasource.text == expected_ogr_uri, "[UI-QGIS-03] Granular Layer Routing Violation."