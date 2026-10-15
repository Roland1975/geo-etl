# tests/tool/test_DEVEX_01_cli.py
# VERSION ID: 07

from pathlib import Path
from unittest.mock import patch, MagicMock
from tools.toggle_aliases import parse_aliases, update_ini_files
from tools.qa_viewer import h3_to_geojson


def test_DEVEX_01_parse_aliases_dag() -> None:
    """
    [TOOL-DEVEX-01] Validates the combinatory string parsing for DAG stage activation.
    Ensures base-10 'idx' values, 'idx' ranges, and explicit primary key 'id's map accurately.
    """
    execution_order = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 10, "id": "build_entity_store"},
        {"idx": 11, "id": "filter_entity_store"},
        {"idx": 20, "id": "build_feature_store"},
        {"idx": 31, "id": "build_isochrones"}
    ]

    # Direct business idx lookup (not 0-based array index)
    assert parse_aliases("10", execution_order) == {"build_entity_store"}
    # Business idx range lookup
    assert parse_aliases("0-11", execution_order) == {
        "ingest_overture_transit",
        "build_entity_store",
        "filter_entity_store"
    }
    # Mixed business idx and explicit primary key id
    assert parse_aliases("10,build_isochrones", execution_order) == {
        "build_entity_store",
        "build_isochrones"
    }
    # Out-of-bounds resilience
    assert parse_aliases("99", execution_order) == set()


@patch("tools.toggle_aliases.Path")
def test_DEVEX_01_update_ini_files_dag(mock_path_cls: MagicMock, tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01] Validates regex-based INI toggling and dynamic routing for the DAG architecture.
    [GLOBAL-ARC-35] Ensures comments are preserved while boolean states are strictly mutated.
    [REG-GEN-SRC-01] Verifies that the Fallback logic resolves dependency flags correctly.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    mock_path_cls.return_value = ini_dir

    execution_order = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 11, "id": "filter_entity_store"}
    ]

    ini_content = """[filter_entity_store]
enabled = False ; inline comment
load_ingest_overture_transit_current_run = True
fallback_dir = data/in/filter_entity_store_stable
"""
    ini_file = ini_dir / "filter_entity_store.ini"
    ini_file.write_text(ini_content)

    update_ini_files({"filter_entity_store"}, execution_order)

    updated_content = ini_file.read_text()

    assert "enabled = True ; inline comment" in updated_content, (
        "The 'enabled' flag was not correctly toggled or the comment was destroyed."
    )
    assert "load_ingest_overture_transit_current_run = False" in updated_content, (
        "Fallback routing violated. It should switch to False since dependency is inactive."
    )
    assert "fallback_dir = data/in/filter_entity_store_stable" in updated_content, (
        "Fallback directory was improperly mutated."
    )


def test_DEVEX_02_qa_viewer_geojson() -> None:
    """
    [TOOL-DEVEX-02] Validates H3 to GeoJSON translation for the QA Viewer.
    """
    h3_hex = "88184a56a3fffff"
    geojson = h3_to_geojson(h3_hex)

    assert geojson["type"] == "FeatureCollection", "Invalid GeoJSON Root."
    assert len(geojson["features"]) == 1, "Missing Feature in collection."
    assert geojson["features"][0]["properties"]["h3_index"] == h3_hex, "Property injection failed."
    assert geojson["features"][0]["geometry"]["type"] == "Polygon", "Geometry type mismatch."
    assert len(geojson["features"][0]["geometry"]["coordinates"][0]) >= 4, "Polygon coordinates missing."