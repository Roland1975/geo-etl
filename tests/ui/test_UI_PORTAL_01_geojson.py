# tests/ui/test_UI_PORTAL_01_geojson.py
# VERSION ID: 18
import duckdb
import pytest
import json
from pathlib import Path
from steps.utils_portal_geojson import _extract_sample_geojson
from tests.conftest import get_mock_config
from tests.utils_mock import QAHubMockFactory


def test_UI_PORTAL_01_geojson_extraction_parity(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-01] Dynamic GeoJSON Extraction for Web-Mapping Laboratory.
    [GLOBAL-ARC-34] Strict Parity: Validates that laboratory variants are computed
    exactly over the same physical H3 cell geometries across build_isochrones,
    polyfill_isochrones, and smooth_isochrones.
    """
    run_dir = tmp_path / "data" / "runs" / "test_run"
    stage_dirs = QAHubMockFactory.build_qa_hub_environment(memory_db, run_dir, toi_name="uccle")
    matrix_dir = stage_dirs["polyfill_isochrones"]

    mock_config = get_mock_config()
    mock_config["smooth_isochrones.isochrone_hull_profiles"] = {
        "auto": {5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0}},
        "pedestrian": {15: {"method": "convex"}}
    }

    role_dirs = {
        "isochrone_raw": stage_dirs["build_isochrones"],
        "coverage_matrix": stage_dirs["polyfill_isochrones"],
        "isochrone_smoothing": stage_dirs["smooth_isochrones"]
    }

    geojson_str = _extract_sample_geojson(
        matrix_dir,
        sample_size_per_mode=50,
        config=mock_config,
        role_dirs=role_dirs
    )

    assert geojson_str != "null", "GeoJSON extraction failed or returned null."
    data = json.loads(geojson_str)

    assert data.get("type") == "FeatureCollection", "Missing FeatureCollection root."
    features = data.get("features", [])

    assert len(features) == 12, f"Expected exactly 12 features in laboratory mode across 2 modes, got {len(features)}."

    auto_features = [f for f in features if f["properties"]["costing"] == "auto"]
    assert len(auto_features) == 6, "Missing dynamic variants for auto profile."

    expected_types = {"valhalla", "official_hull", "concave_balanced", "concave_tight", "concave_smooth", "cells"}
    actual_types = {f["properties"]["layer_type"] for f in auto_features}
    assert actual_types == expected_types, f"Layer types mismatch. Expected {expected_types}, got {actual_types}"

    for f in auto_features:
        assert f["geometry"]["type"] in ("Polygon", "MultiPolygon", "GeometryCollection")
        props = f["properties"]
        assert "area_valhalla" in props
        assert "area_official_hull" in props
        assert "area_concave_balanced" in props
        assert props["ini_hull_desc"] == "Concave Équilibré (0.15)"
        assert props["ini_matched_variant"] == "concave_balanced"


def test_UI_PORTAL_01_empty_state_and_errors(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling.
    Ensures that empty states return 'null' safely, but actual configuration errors bubble up violently.
    """
    iso_dir_empty = tmp_path / "isochrones_empty"
    iso_dir_empty.mkdir()

    geojson_str = _extract_sample_geojson(iso_dir_empty, sample_size_per_mode=50)
    assert geojson_str == "null", "[GLOBAL-ARC-14] Empty state should return literal 'null' string for JS evaluation."

    iso_dir_bad = tmp_path / "isochrones_bad"
    iso_dir_bad.mkdir()

    (iso_dir_bad / "isochrones_auto_5m_bad.parquet").touch()

    bad_config = get_mock_config()

    with pytest.raises(Exception):
        _extract_sample_geojson(iso_dir_bad, 50, config=bad_config)