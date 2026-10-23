# tests/tool/test_DEVEX_01_cli.py
# VERSION ID: 12

import time
from pathlib import Path
from config.settings import load_config
from tools.toggle_aliases import parse_aliases, generate_override_file, update_ini_files
from tools.qa_viewer import h3_to_geojson


def test_DEVEX_01_parse_aliases_dag() -> None:
    """
    [TOOL-DEVEX-01] Validates the combinatory string parsing for DAG stage activation.
    Ensures base-10 'idx' values, 'idx' ranges, and explicit primary key 'id's map accurately.
    """
    execution_order = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 10, "id": "build_entity_store"},
        {"idx": 11, "id": "build_entity_clipped_store"},
        {"idx": 12, "id": "filter_entity_store"},
        {"idx": 20, "id": "build_feature_store"},
        {"idx": 31, "id": "build_isochrones"}
    ]

    assert parse_aliases("10", execution_order) == {"build_entity_store"}
    assert parse_aliases("0-12", execution_order) == {
        "ingest_overture_transit",
        "build_entity_store",
        "build_entity_clipped_store",
        "filter_entity_store"
    }
    assert parse_aliases("10,build_isochrones", execution_order) == {
        "build_entity_store",
        "build_isochrones"
    }
    assert parse_aliases("99", execution_order) == set()


def test_DEVEX_01_non_destructive_override_generation_and_resolution(tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-35] Validates non-destructive override generation:
    1. Base config/ini/*.ini files remain 100% untouched.
    2. Every generated override/ISO_<date>_override.ini systematically stamps [global] active_toi
       and [ingest_overture_transit] overture_release + overture_source_dataset without legacy fallback_dir noise.
    3. Case B (Partial selection) & Case A (Full DAG selection) resolve accurately via load_config.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    override_dir = tmp_path / "override"
    override_dir.mkdir()
    runs_dir = tmp_path / "runs"
    compat_stage = runs_dir / "ISO_20261020T100000_2026-10-21.0_uccle_commune_uccle_commune" / "00_ingest_overture_transit"
    compat_stage.mkdir(parents=True)
    (compat_stage / "places_place.parquet").write_bytes(b"PAR1")

    execution_order = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 12, "id": "filter_entity_store"}
    ]

    global_ini = ini_dir / "00_global.ini"
    global_ini.write_text(
        "[global]\n"
        "active_toi = uccle_commune\n"
        "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n",
        encoding="utf-8"
    )

    ingest_ini = ini_dir / "ingest_overture_transit.ini"
    ingest_raw = (
        "[ingest_overture_transit]\n"
        "enabled = True\n"
        "depends_on = []\n"
        "overture_release = 2026-10-21.0\n"
        "overture_source_dataset = uccle_commune\n"
    )
    ingest_ini.write_text(ingest_raw, encoding="utf-8")

    filter_ini = ini_dir / "filter_entity_store.ini"
    filter_raw = (
        "[filter_entity_store]\n"
        "enabled = True\n"
        'depends_on = ["ingest_overture_transit"]\n'
        "load_ingest_overture_transit_current_run = True\n"
        "fallback_ingest_overture_transit_dir = data/in/ingest_overture_transit_stable\n"
        "fallback_dir = data/in/filter_entity_store_stable\n"
    )
    filter_ini.write_text(filter_raw, encoding="utf-8")

    override_b = update_ini_files(
        {"filter_entity_store"},
        execution_order,
        ini_dir_name=ini_dir.as_posix(),
        override_dir=override_dir,
        runs_base_dir=runs_dir
    )

    assert ingest_ini.read_text(encoding="utf-8") == ingest_raw, "Immutable SSOT INI was modified!"
    assert filter_ini.read_text(encoding="utf-8") == filter_raw, "Immutable SSOT INI was modified!"
    assert override_b.exists()

    override_b_content = override_b.read_text(encoding="utf-8")
    assert "[global]\nactive_toi = uccle_commune" in override_b_content
    assert (
        "[ingest_overture_transit]\n"
        "overture_release = 2026-10-21.0\n"
        "overture_source_dataset = uccle_commune\n"
        "enabled = false"
    ) in override_b_content
    assert "[filter_entity_store]\nenabled = true" in override_b_content
    assert "load_ingest_overture_transit_current_run = false" in override_b_content
    assert f"fallback_ingest_overture_transit_dir = {compat_stage.as_posix()}" in override_b_content
    assert "\nfallback_dir =" not in override_b_content

    merged_b = load_config(
        ini_dir_name=ini_dir.as_posix(),
        override_dir_name=override_dir.as_posix(),
        apply_override=True
    )
    assert merged_b["ingest_overture_transit.enabled"] is False
    assert merged_b["filter_entity_store.enabled"] is True
    assert merged_b["filter_entity_store.load_ingest_overture_transit_current_run"] is False

    time.sleep(1.1)
    override_a = generate_override_file(
        {"ingest_overture_transit", "filter_entity_store"},
        execution_order,
        ini_dir_name=ini_dir.as_posix(),
        override_dir=override_dir
    )
    assert override_a.exists()
    override_a_content = override_a.read_text(encoding="utf-8")
    assert "[global]\nactive_toi = uccle_commune" in override_a_content
    assert (
        "[ingest_overture_transit]\n"
        "overture_release = 2026-10-21.0\n"
        "overture_source_dataset = uccle_commune"
    ) in override_a_content

    merged_a = load_config(
        ini_dir_name=ini_dir.as_posix(),
        override_dir_name=override_dir.as_posix(),
        apply_override=True
    )
    assert merged_a["ingest_overture_transit.enabled"] is True
    assert merged_a["filter_entity_store.enabled"] is True
    assert merged_a["filter_entity_store.load_ingest_overture_transit_current_run"] is True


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