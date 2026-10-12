# tests/test_UI_PORTAL_01_geojson.py
# VERSION ID: 15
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
    exactly over the same physical H3 cell geometries, and that the UI properties
    strictly reflect the active INI CONFIG without fallback.
    [GLOBAL-ARC-28] Strictly uses QAHubMockFactory to decouple setup boilerplate.
    """
    run_dir = tmp_path / "data" / "runs" / "test_run"
    step_dirs = QAHubMockFactory.build_qa_hub_environment(memory_db, run_dir, toi_name="uccle")
    # [DAG-ARCHITECTURE] Reflète la vraie nomenclature des dossiers générés par le mock
    step4_dir = step_dirs["alias_25__build_isochrones"]
    
    mock_config = get_mock_config()
    mock_config["alias_25__build_isochrones.isochrone_hull_profiles"] = {
        "auto": {5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0}},
        "pedestrian": {15: {"method": "convex"}}
    }
    
    # Execute extraction
    geojson_str = _extract_sample_geojson(step4_dir, sample_size_per_mode=50, config=mock_config)
    
    assert geojson_str != "null", "GeoJSON extraction failed or returned null."
    data = json.loads(geojson_str)
    
    assert data.get("type") == "FeatureCollection", "Missing FeatureCollection root."
    features = data.get("features", [])
    
    # 6 features for auto_5m (Valhalla, Official, Balanced, Tight, Smooth, Cells) 
    # + 6 features for pedestrian_15m (The laboratory ALWAYS generates the 3 concave variants for benchmarking, even if official is convex) = 12 total features
    assert len(features) == 12, f"Expected exactly 12 features in laboratory mode across 2 modes, got {len(features)}."
    
    # Isolate auto features to check specific concave injections
    auto_features = [f for f in features if f["properties"]["costing"] == "auto"]
    assert len(auto_features) == 6, "Missing dynamic variants for auto profile."
    
    expected_types = {"valhalla", "official_hull", "concave_balanced", "concave_tight", "concave_smooth", "cells"}
    actual_types = {f["properties"]["layer_type"] for f in auto_features}
    assert actual_types == expected_types, f"Layer types mismatch. Expected {expected_types}, got {actual_types}"
    
    for f in auto_features:
        assert f["geometry"]["type"] in ("Polygon", "MultiPolygon", "GeometryCollection"), "Expected polygonal geometry representation."
        props = f["properties"]
        assert "area_valhalla" in props
        assert "area_official_hull" in props
        assert "area_concave_balanced" in props
        
        # [GLOBAL-ARC-34] UI Labeling exact match
        assert props["ini_hull_desc"] == "Concave Équilibré (0.15)"
        assert props["ini_matched_variant"] == "concave_balanced"
        
        # Verify coordinates reprojection to WGS84
        coords = f["geometry"]["coordinates"] if f["geometry"]["type"] != "GeometryCollection" else f["geometry"]["geometries"][0]["coordinates"]
        while isinstance(coords, list) and len(coords) > 0 and isinstance(coords[0], list):
            coords = coords[0]
            
        if coords:
            lon = coords[0]
            assert lon < 180, "[UI-PORTAL-01] Coordinates appear to not be reprojected to WGS84."

def test_UI_PORTAL_01_empty_state_and_errors(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling.
    Ensures that empty states return 'null' safely, but actual configuration errors bubble up violently.
    """
    step4_dir = tmp_path / "step_4_empty"
    step4_dir.mkdir()
    
    geojson_str = _extract_sample_geojson(step4_dir, sample_size_per_mode=50)
    assert geojson_str == "null", "[GLOBAL-ARC-14] Empty state should return literal 'null' string for JS evaluation."
    
    step4_dir_bad = tmp_path / "step_4_bad"
    step4_dir_bad.mkdir()
    
    # Create fake parquet to trigger extraction logic, but pass an invalid config
    (step4_dir_bad / "isochrones_auto_5m_bad.parquet").touch()
    
    bad_config = get_mock_config()
    # Intentionally omitted alias_routing.isochrone_hull_profiles to trigger Exception
    
    with pytest.raises(Exception):
        _extract_sample_geojson(step4_dir_bad, 50, config=bad_config)