# tests/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 02
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from config.settings import StrictConfig
from steps.utils_execution import get_max_threads, resolve_step_input_dir, trigger_continuous_audits

def test_GLOBAL_ARC_25_get_max_threads_fail_fast() -> None:
    """
    [GLOBAL-ARC-25] Strict Config Enforcement.
    Ensures get_max_threads raises a KeyError natively when missing, without fallback to 12.
    """
    config = StrictConfig()
    
    # Key intentionally omitted to verify the violent Fail-Fast [GLOBAL-ARC-25]
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
        get_max_threads(config)
        
    config["global.max_threads"] = 8
    assert get_max_threads(config) == 8, "Failed to extract valid thread configuration."

def test_REG_GEN_SRC_01_resolve_step_input_dir(tmp_path: Path) -> None:
    """
    [REG-GEN-SRC-01] Data Routing Strategy.
    Validates the correct path resolution for both current run and fallback directories.
    """
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    
    # Test 1: Current Run
    config["step_2.load_step_1_current_run"] = True
    config["step_2.in_fallback_dir"] = "data/in/fallback"
    
    path_current = resolve_step_input_dir(config, run_dir, current_step_id=2, dependency_step_id=1)
    assert path_current.name == "step_1", "Directory should resolve to 'step_1'."
    assert path_current.parent.name == "test_run", "Directory should be inside the current run folder."
    
    # Test 2: Fallback Run
    config["step_2.load_step_1_current_run"] = False
    path_fallback = resolve_step_input_dir(config, run_dir, current_step_id=2, dependency_step_id=1)
    assert path_fallback.as_posix() == "data/in/fallback", "Failed to resolve standard fallback directory."
    
    # Test 3: Custom Fallback Key (Used predominantly in Step 5 due to dual-dependency)
    config["step_5.load_step_3_current_run"] = False
    config["step_5.in_fallback_dir_step_3"] = "data/custom/fallback"
    
    path_custom = resolve_step_input_dir(
        config, 
        run_dir, 
        current_step_id=5, 
        dependency_step_id=3, 
        custom_fallback_key="step_5.in_fallback_dir_step_3"
    )
    assert path_custom.as_posix() == "data/custom/fallback", "Failed to resolve custom fallback directory."

@patch("steps.utils_audit.export_step_audit_yaml")
@patch("core.utils_execution.generate_txt_audit_step")
@patch("core.engine.get_duckdb_connection")
def test_GLOBAL_ARC_31_trigger_continuous_audits(mock_get_conn: MagicMock, mock_txt_audit: MagicMock, mock_yaml_audit: MagicMock, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-31] Code Deduplication.
    Ensures the audit trigger correctly orchestrates the connections and callbacks.
    Mocks target the absolute module path due to the local imports mechanism preventing circular dependencies.
    """
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    mock_txt_audit.return_value = Path("dummy.txt")
    mock_yaml_audit.return_value = Path("dummy.yaml")
    
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    exported_files = [Path("file1.parquet")]
    
    trigger_continuous_audits(config, run_dir, "1", exported_files)
    
    # Validate connection context
    mock_get_conn.assert_called_once_with(config, context_id="audit_step_1")
    
    # Validate audit handlers calls
    mock_txt_audit.assert_called_once_with("test_run", Path("."), mock_conn, exported_files, step_id="1")
    mock_yaml_audit.assert_called_once_with(config, run_dir, "1", exported_files)
    
    # Validate cleanup
    mock_conn.close.assert_called_once()
    
    # Test early return on empty file list
    mock_get_conn.reset_mock()
    trigger_continuous_audits(config, run_dir, "2", [])
    mock_get_conn.assert_not_called()