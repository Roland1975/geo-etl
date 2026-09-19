# tests/test_step_99.py
# VERSION ID: N7K2F
import pytest
import os
from pathlib import Path
from unittest.mock import patch, MagicMock
from steps.step_99 import run_step_99

@patch("steps.step_99.run_spatial_analytics_audit")
@patch("steps.step_99.run_semantic_matrix_audit")
@patch("steps.step_99.get_duckdb_connection")
def test_step99_execution(mock_get_conn, mock_semantic, mock_spatial):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Verify that the automated QA pipeline executes correctly and honors granular configuration flags without executing actual I/O.
    * Test Data Rationale: Employs mocked underlying tools to isolate the orchestration logic.
    * Tested Rules: [REG-QA-01], [REG-QA-02].
    * Expected Outcome: Both audit functions are triggered exactly once with the appropriate parameters based on settings.ini mock, and the database connection closes cleanly.
    * Example: The orchestrator connects, calls semantic(), calls spatial(), and disconnects.
    """
    # Simulate an active isolated database connection
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    
    config = {
        "step_99.enabled": True,
        "step_99.run_semantic_matrix": True,
        "step_99.run_spatial_analytics": True
    }
    
    # Using a mock path simulating fake_base/data/runs/ISO_test
    run_dir = os.path.join("fake_base", "data", "runs", "ISO_test")
    
    # Execute the step orchestrator
    run_step_99(config, run_dir)
    
    # Asserts using pathlib.Path to match the actual logic
    expected_base_dir = Path("fake_base")
    
    mock_get_conn.assert_called_once()
    mock_semantic.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_spatial.assert_called_once_with("ISO_test", expected_base_dir, mock_conn)
    mock_conn.close.assert_called_once()