# tests/tool/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: 06
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path
from typing import Dict, Any

from steps.qa_40_spatial import run_spatial_analytics_audit

@patch("steps.qa_40_spatial.generate_html_dashboard")
@patch("steps.qa_40_spatial.load_spatial_audit_yaml")
def test_TOOL_AUDIT_05_spatial_analytics_orchestration(
    mock_load_yaml: MagicMock,
    mock_gen_html: MagicMock,
    tmp_path: Path
) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics Dashboard Generation.
    Validates the orchestration of the spatial QA controller.
    """
    # Mocking different return values for the 3 roles
    def side_effect(roles: Dict[str, Path], role: str) -> Dict[str, Any]:
        if role == "spatial_feature_store": return {"fs_metric": 100}
        if role == "coverage_matrix": return {"cov_metric": 200}
        if role == "accessibility_metrics": return {"acc_metric": 300}
        return {}
        
    mock_load_yaml.side_effect = side_effect
    
    role_dirs = {
        "spatial_feature_store": tmp_path / "fs",
        "coverage_matrix": tmp_path / "cov",
        "accessibility_metrics": tmp_path / "acc"
    }
    
    run_spatial_analytics_audit("test_run", tmp_path, role_dirs, tmp_path)
    
    assert mock_gen_html.call_count == 1, "Expected the HTML dashboard generator to be called exactly once."
    
    call_args = mock_gen_html.call_args[0]
    assert call_args[0] == {"fs_metric": 100}, "Feature Store data mismatched."
    assert call_args[1] == {"cov_metric": 200}, "Coverage Matrix data mismatched."
    assert call_args[2] == {"acc_metric": 300}, "Accessibility Metrics data mismatched."