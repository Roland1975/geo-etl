# tests/global_arc/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 06
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from config.settings import StrictConfig
from steps.utils_execution import get_max_threads, resolve_dependencies, trigger_continuous_audits

def test_GLOBAL_ARC_25_get_max_threads_fail_fast() -> None:
    """
    [GLOBAL-ARC-25] Strict Config Enforcement.
    Ensures get_max_threads raises a KeyError natively when missing.
    """
    config = StrictConfig()
    with pytest.raises(KeyError, match="GLOBAL-ARC-25"):
        get_max_threads(config)
        
    config["global.max_threads"] = 8
    assert get_max_threads(config) == 8

def test_REG_GEN_SRC_01_resolve_dependencies(tmp_path: Path) -> None:
    """
    [REG-GEN-SRC-01] Data Routing Strategy (DAG).
    Validates the correct path resolution for both current run and fallback directories using DAG logic.
    """
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    
    config["alias_15__filter_entity_store.depends_on"] = ["alias_10__build_entity_store", "alias_historic"]
    
    config["alias_15__filter_entity_store.load_alias_10__build_entity_store_current_run"] = True
    
    config["alias_15__filter_entity_store.load_alias_historic_current_run"] = False
    config["alias_historic.fallback_dir"] = "data/in/historic"
    
    inputs_dict = resolve_dependencies(config, run_dir, "alias_15__filter_entity_store")
    
    assert "alias_10__build_entity_store" in inputs_dict, "Missing current run dependency resolution."
    assert inputs_dict["alias_10__build_entity_store"] == run_dir / "alias_10__build_entity_store"
    
    assert "alias_historic" in inputs_dict, "Missing fallback run dependency resolution."
    assert inputs_dict["alias_historic"].as_posix() == "data/in/historic"

@patch("steps.utils_audit.export_step_audit_yaml")
@patch("steps.utils_audit.generate_txt_audit_step")
@patch("core.engine.get_duckdb_connection")
def test_GLOBAL_ARC_31_trigger_continuous_audits(mock_get_conn: MagicMock, mock_txt_audit: MagicMock, mock_yaml_audit: MagicMock, tmp_path: Path) -> None:
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    mock_txt_audit.return_value = Path("dummy.txt")
    mock_yaml_audit.return_value = Path("dummy.yaml")
    
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    exported_files = [Path("file1.parquet")]
    
    trigger_continuous_audits(config, run_dir, "alias_10__build_entity_store", exported_files)
    
    mock_get_conn.assert_called_once_with(config, context_id="audit_step_alias_10__build_entity_store")
    mock_txt_audit.assert_called_once_with("test_run", Path("."), mock_conn, exported_files, step_id="alias_10__build_entity_store")
    mock_yaml_audit.assert_called_once_with(config, run_dir, "alias_10__build_entity_store", exported_files)
    mock_conn.close.assert_called_once()