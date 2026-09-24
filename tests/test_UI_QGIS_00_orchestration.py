# tests/test_UI_QGIS_00_orchestration.py
# VERSION ID: TUQ05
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
    """Helper method to populate the StrictConfig and avoid KeyErrors."""
    config = get_mock_config()
    config[f"{step_prefix}.enabled"] = True
    config[f"{step_prefix}.input_dir"] = tmp_path.as_posix()
    config["global.export_parquet"] = False
    config["global.toi"] = [4.34, 50.80, 4.37, 50.82]
    
    for schema in OVERTURE_SCHEMAS:
        config[f"{step_prefix}.{schema}"] = False
    config[f"{step_prefix}.places_place"] = True
    
    return config

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_audit_workspaces")
def test_UI_QGIS_orchestration_step_1(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    """
    config = _prepare_config("step_1", tmp_path)
    config["step_1.h3_resolutions"] = [8]
    config["step_1.segmentize_step_m"] = 5.0
    
    run_step_1(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Step 1 QGIS Audit generation was bypassed by the orchestrator."

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_audit_workspaces")
def test_UI_QGIS_orchestration_step_2(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    """
    config = _prepare_config("step_2", tmp_path)
    config["step_2.places_place_categories"] = ["*"]
    config["step_2.confidence"] = 0.5
    
    run_step_2(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Step 2 QGIS Audit generation was bypassed by the orchestrator."

@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_fragmentation_workspaces")
def test_UI_QGIS_orchestration_step_3(mock_gen: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    """
    config = _prepare_config("step_3", tmp_path)
    config["step_3.prune_debris_area_m2"] = 1.0
    config["step_3.prune_debris_length_m"] = 0.1
    config["step_1.h3_resolutions"] = [8]
    
    run_step_3(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Step 3 Fragmentation Audit generation was bypassed by the orchestrator."

@patch("requests.Session.post")
@patch("core.qgis_workspaces.QGISWorkspaceGenerator.generate_routing_workspaces")
def test_UI_QGIS_orchestration_step_4(mock_gen: MagicMock, mock_post: MagicMock, tmp_path: Path) -> None:
    """
    [UI-QGIS-12] Orchestration Hook Enforcement.
    """
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}}]
    }
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    config = _prepare_config("step_4", tmp_path)
    config["step_4.valhalla_api_url"] = "http://mock"
    config["step_4.isochrone_costing_models"] = ["auto"]
    config["step_4.isochrone_contours_minutes"] = [5]
    config["step_4.isochrone_smoothing_profiles"] = {}
    config["step_1.h3_resolutions"] = [8]
    
    # [GLOBAL-ARC-28] Generate a real (minimal) Parquet file with schema
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    input_file = input_dir / "places_place_test_toi.parquet"
    
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    conn.execute(f"""
        COPY (
            SELECT 
                'test_id' AS id, 
                'places' AS theme, 
                'place' AS type, 
                ST_GeomFromText('POINT(0 0)') AS geometry, 
                [888]::BIGINT[] as h3_res8
        ) TO '{input_file.as_posix()}' (FORMAT PARQUET)
    """)
    conn.close()
    
    config["step_4.input_dir"] = input_dir.as_posix()
    
    run_step_4(config, tmp_path)
    assert mock_gen.call_count == 1, "[UI-QGIS-12] Step 4 Routing Audit generation was bypassed by the orchestrator."