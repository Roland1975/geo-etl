# tests/tool/test_DEVEX_01_cli.py
# VERSION ID: 06
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from tools.toggle_aliases import parse_aliases, update_ini_files
from tools.qa_viewer import h3_to_geojson

def test_DEVEX_01_parse_aliases_dag() -> None:
    """
    [TOOL-DEVEX-01] Validates the combinatory string parsing for DAG alias activation.
    Ensures indices and ranges correctly map to the logical execution_order array.
    """
    execution_order = [
        "alias_05__ingest_overture_transit", 
        "alias_10__build_entity_store", 
        "alias_15__filter_entity_store", 
        "alias_20__build_feature_store", 
        "alias_25__build_isochrones"
    ]
    
    # Validation index direct
    assert parse_aliases("1", execution_order) == {"alias_10__build_entity_store"}
    # Validation range
    assert parse_aliases("0-2", execution_order) == {"alias_05__ingest_overture_transit", "alias_10__build_entity_store", "alias_15__filter_entity_store"}
    # Validation mixte avec noms explicites
    assert parse_aliases("1,alias_25__build_isochrones", execution_order) == {"alias_10__build_entity_store", "alias_25__build_isochrones"}
    # Résilience hors limites
    assert parse_aliases("99", execution_order) == set()

@patch("tools.toggle_aliases.Path")
def test_DEVEX_01_update_ini_files_dag(mock_path_cls: MagicMock, tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01] Validates regex-based INI toggling and dynamic routing pour l'architecture DAG.
    [GLOBAL-ARC-35] Ensures inline comments are preserved while boolean states are strictly mutated.
    [REG-GEN-SRC-01] Verifies that the Fallback logic resolves dependency flags correctly.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    mock_path_cls.return_value = ini_dir
    
    execution_order = ["alias_05__ingest_overture_transit", "alias_15__filter_entity_store"]
    
    # Mocking INI with inline comments and explicit dependency variables
    ini_content = """[alias_15__filter_entity_store]
enabled = False ; inline comment
load_alias_05__ingest_overture_transit_current_run = True
fallback_dir = data/in/alias_15__filter_entity_store_stable
"""
    ini_file = ini_dir / "02_alias.ini"
    ini_file.write_text(ini_content)
    
    # Activate alias_15__filter_entity_store only (alias_05__ingest_overture_transit is explicitly inactive)
    update_ini_files({"alias_15__filter_entity_store"}, execution_order)
    
    updated_content = ini_file.read_text()
    
    # Assertion 1: Alias is activated and comments survive
    assert "enabled = True ; inline comment" in updated_content, "The 'enabled' flag was not correctly toggled or the comment was destroyed."
    
    # Assertion 2: Fallback routing strictly switches to False since upstream dependency is inactive [REG-GEN-SRC-01]
    assert "load_alias_05__ingest_overture_transit_current_run = False" in updated_content, "Fallback routing violated. It should switch to False since dependency is inactive."
    
    # Assertion 3: Native string configuration is untouched
    assert "fallback_dir = data/in/alias_15__filter_entity_store_stable" in updated_content, "Fallback directory was improperly mutated."

def test_DEVEX_02_qa_viewer_geojson() -> None:
    """
    [TOOL-DEVEX-02] Validates H3 to GeoJSON translation for the QA Viewer.
    """
    # Brussels resolution 8 cell
    h3_hex = "88184a56a3fffff" 
    geojson = h3_to_geojson(h3_hex)
    
    assert geojson["type"] == "FeatureCollection", "Invalid GeoJSON Root."
    assert len(geojson["features"]) == 1, "Missing Feature in collection."
    assert geojson["features"][0]["properties"]["h3_index"] == h3_hex, "Property injection failed."
    assert geojson["features"][0]["geometry"]["type"] == "Polygon", "Geometry type mismatch."
    assert len(geojson["features"][0]["geometry"]["coordinates"][0]) >= 4, "Polygon coordinates missing."