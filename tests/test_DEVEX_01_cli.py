# tests/test_DEVEX_01_cli.py
# VERSION ID: 03
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from tools.toggle_steps import parse_steps, update_ini_files
from tools.qa_viewer import h3_to_geojson

def test_DEVEX_01_parse_steps() -> None:
    """
    [TOOL-DEVEX-01] Validates the combinatory string parsing for step activation.
    Ensures ranges and discrete integers are correctly merged into a set.
    """
    assert parse_steps("1") == {1}
    assert parse_steps("0-2") == {0, 1, 2}
    assert parse_steps("1,4-5") == {1, 4, 5}
    assert parse_steps("99") == {99}
    assert parse_steps("1, 3, 5") == {1, 3, 5}

@patch("tools.toggle_steps.Path")
def test_DEVEX_01_update_ini_files(mock_path_cls: MagicMock, tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01] Validates regex-based INI toggling and dynamic routing.
    [GLOBAL-ARC-35] Ensures inline comments are preserved while boolean states are strictly mutated.
    [REG-GEN-SRC-01] Verifies that the Fallback logic (load_step_X_current_run) resolves correctly
    without touching the isolated in_fallback_dir.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    mock_path_cls.return_value = ini_dir
    
    # Mocking step_1.ini with inline comments and explicit fallback routing variables
    ini_content = "[step_1]\nenabled = False ; inline comment\nload_step_0_current_run = True\nin_fallback_dir = data/in/step_0_stable\n"
    ini_file = ini_dir / "02_step_1.ini"
    ini_file.write_text(ini_content)
    
    # Activate step 1 only (Step 0 is explicitly inactive)
    update_ini_files({1})
    
    updated_content = ini_file.read_text()
    
    # Assertion 1: Step is activated and comments survive
    assert "enabled = True ; inline comment" in updated_content, "The 'enabled' flag was not correctly toggled or the comment was destroyed."
    
    # Assertion 2: Fallback routing strictly switches to False since step 0 is inactive [REG-GEN-SRC-01]
    assert "load_step_0_current_run = False" in updated_content, "Fallback routing violated. It should switch to False since step 0 is inactive."
    
    # Assertion 3: Fallback directory is strictly encapsulated and untouched
    assert "in_fallback_dir = data/in/step_0_stable" in updated_content, "Fallback directory was improperly mutated."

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