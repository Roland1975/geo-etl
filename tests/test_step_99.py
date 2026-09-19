# VERSION ID: TS929
import os
from pathlib import Path
from unittest.mock import patch, MagicMock
from steps.step_99 import run_step_99
from config.settings import StrictConfig

@patch("steps.step_99.generate_qa_portal")
@patch("steps.step_99.run_spatial_analytics_audit")
@patch("steps.step_99.run_semantic_matrix_audit")
@patch("steps.step_99.get_duckdb_connection")
def test_step99_execution(mock_get_conn: MagicMock, mock_semantic: MagicMock, mock_spatial: MagicMock, mock_portal: MagicMock) -> None:
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    
    config = StrictConfig()
    config["step_99.enabled"] = True
    config["step_99.run_semantic_matrix"] = True
    config["step_99.run_spatial_analytics"] = True
    
    run_dir = Path("fake_base") / "data" / "runs" / "ISO_test"
    
    run_step_99(config, run_dir)
    
    expected_base_dir = Path("fake_base")
    
    mock_get_conn.assert_called_once()
    mock_semantic.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_spatial.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_portal.assert_called_once_with("ISO_test", expected_base_dir)
    mock_conn.close.assert_called_once()