# tests/test_UI_QGIS_00_orchestration.py
# VERSION ID: TUQ51
import pytest
import duckdb
from pathlib import Path
from unittest.mock import patch, MagicMock

from steps.step_1 import run_step_1
from steps.step_2 import run_step_2
from steps.step_3 import run_step_3
from steps.step_4 import run_step_4
from config.settings import OVERTURE_SCHEMAS, StrictConfig
from tests.conftest import get_mock_config

def _prepare_config(step_prefix: str, tmp_path: Path) -> StrictConfig:
    config = get_mock_config()
    config[f"{step_prefix}.enabled"] = True
    config[f"{step_prefix}.input_dir"] = tmp_path.as_posix()
    config["global.export_parquet"] = False
    config["global.toi"] = [4.34, 50.80, 4.37, 50.82]
    config["ui_qgis.sample_size"] = 10
    
    # Injecting global thread limiter, missing modular constraints and habitable road filters for StrictConfig
    config["global.max_threads"] = 6
    config["step_1.segmentize_step_m"] = 5.0
    config["step_2.building_min_area_m2"] = 20.0
    config["step_2.dedup_h3_resolution"] = 15
    config["step_3.target_resolutions"] = [9, 10]
    config["step_4.habitable_roads_classes"] = ["primary", "secondary", "tertiary", "residential"]
    config["step_4.valhalla_timeout_sec"] = 30
    config["step_4.transit_time"] = "2026-09-30T08:00:00"
    
    for schema in OVERTURE_SCHEMAS:
        config[f"{step_prefix}.{schema}"] = False
    config[f"{step_prefix}.places_place"] = True
    
    return config

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_audit_workspaces")
def test_UI_QGIS_12_orchestration_step_1(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    Ensures Step 1 securely triggers the QGIS Audit Workspace generation before exiting.
    """
    config = _prepare_config("step_1", tmp_path)
    config["step_1.h3_resolutions"] = [8]
    run_step_1(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Orchestration Hook Violation: UI generation was bypassed in Step 1."

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_audit_workspaces")
def test_UI_QGIS_12_orchestration_step_2(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    Ensures Step 2 securely triggers the QGIS Audit Workspace generation before exiting.
    """
    config = _prepare_config("step_2", tmp_path)
    config["step_2.places_place_categories"] = ["*"]
    config["step_2.confidence"] = 0.5
    run_step_2(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Orchestration Hook Violation: UI generation was bypassed in Step 2."

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_feature_store_workspaces")
def test_UI_QGIS_12_orchestration_step_3(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    Ensures Step 3 securely triggers the QGIS Feature Store generation before exiting.
    Validates that it iterates strictly over target_resolutions.
    """
    config = _prepare_config("step_3", tmp_path)
    config["step_1.h3_resolutions"] = [8, 9, 10]
    config["step_3.target_resolutions"] = [9, 10]
    
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    dummy_pq = input_dir / "places_place_test_toi.parquet"
    conn = duckdb.connect(':memory:')
    conn.execute("LOAD spatial;")
    conn.execute(f"COPY (SELECT 'poi_1' AS id, 'places' AS theme, 'place' AS type, [622053393961615359]::BIGINT[] AS h3_res8, [622053393961615359]::BIGINT[] AS h3_res9, [622053393961615359]::BIGINT[] AS h3_res10) TO '{dummy_pq.as_posix()}' (FORMAT PARQUET)")
    conn.close()
    config["step_3.input_dir"] = input_dir.as_posix()
    
    run_step_3(config, tmp_path)
    
    # Asserting exactly 2 calls since target_resolutions is [9, 10]
    assert mock_gen.call_count == 2, "[UI-QGIS-12] Orchestration Hook Violation: UI generation failed to iterate correctly over target_resolutions in Step 3."

@patch("requests.Session.post")
@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_matrix_workspaces")
def test_UI_QGIS_12_orchestration_step_4(mock_gen: MagicMock, mock_post: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    Ensures Step 4 securely triggers the QGIS Coverage Matrix generation before exiting.
    """
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    config = _prepare_config("step_4", tmp_path)
    config["step_4.valhalla_api_url"] = "http://mock"
    config["step_4.routing_profiles"] = [{"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9}]
    config["step_4.isochrone_smoothing_profiles"] = {}
    
    input_dir = tmp_path / "in"
    input_dir.mkdir(exist_ok=True)
    input_file = input_dir / "transportation_segment_test_toi.parquet"
    
    conn = duckdb.connect(':memory:')
    conn.execute("LOAD spatial;")
    conn.execute(f"COPY (SELECT 'test_id' AS id, 'transportation' AS theme, 'segment' AS type, ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)') AS geometry, [888]::BIGINT[] as h3_res8, {{'class': 'primary'}} AS misc) TO '{input_file.as_posix()}' (FORMAT PARQUET)")
    conn.close()
    
    config["step_4.input_dir"] = input_dir.as_posix()
    
    run_step_4(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Orchestration Hook Violation: UI generation was bypassed in Step 4."