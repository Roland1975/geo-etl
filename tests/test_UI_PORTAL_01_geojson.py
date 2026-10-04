# tests/test_UI_PORTAL_01_geojson.py
# VERSION ID: 10
import duckdb
import pytest
import json
from pathlib import Path
from steps.step_99_portal import _extract_sample_geojson
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

def test_UI_PORTAL_01_geojson_extraction_parity(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-01] Dynamic GeoJSON Extraction for Web-Mapping Laboratory.
    [GLOBAL-ARC-34] Strict Parity: Validates that laboratory variants are computed
    exactly over the same physical H3 cell geometries, and that the UI properties
    strictly reflect the active INI CONFIG without fallback.
    [GLOBAL-ARC-28] Strictly uses ContractMockBuilder.
    """
    step4_dir = tmp_path / "step_4"
    step4_dir.mkdir()
    
    pq_path = step4_dir / "isochrones_auto_5m_test.parquet"
    contract = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    
    # Coordinates in Belgian Lambert 2008 (EPSG:3812) -> roughly Brussels
    rows = [{
        "origin_h3": "622053393961615359::BIGINT",
        "costing": "'auto'",
        "contour": "5",
        "h3_cell_res9": "622053393961615359::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
        "is_island": "FALSE"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_iso", contract, rows)
    memory_db.execute(f"COPY mock_iso TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    mock_config = get_mock_config()
    mock_config["step_4.isochrone_hull_profiles"] = {"auto": {5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0}}}
    
    # Execute extraction
    geojson_str = _extract_sample_geojson(step4_dir, sample_size_per_mode=50, config=mock_config)
    
    assert geojson_str != "null", "GeoJSON extraction failed or returned null."
    data = json.loads(geojson_str)
    
    assert data.get("type") == "FeatureCollection", "Missing FeatureCollection root."
    features = data.get("features", [])
    assert len(features) == 6, f"Expected exactly 6 features in laboratory mode, got {len(features)}."
    
    expected_types = {"valhalla", "official_hull", "concave_balanced", "concave_tight", "concave_smooth", "cells"}
    actual_types = {f["properties"]["layer_type"] for f in features}
    assert actual_types == expected_types, f"Layer types mismatch. Expected {expected_types}, got {actual_types}"
    
    for f in features:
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
    # Intentionally omitted step_4.isochrone_hull_profiles to trigger Exception
    
    with pytest.raises(Exception):
        _extract_sample_geojson(step4_dir_bad, 50, config=bad_config)