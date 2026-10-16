# tests/global_arc/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 08

import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from config.settings import StrictConfig
from steps.utils_execution import (
    get_max_threads,
    get_stage_dir_name,
    get_stage_run_dir,
    resolve_dependencies,
    trigger_continuous_audits
)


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
    Validates path resolution for both current run (prefixed with <idx:02d>_<id>)
    and fallback directories using DAG logic.
    """
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"

    config["dag.execution_order"] = [
        {"idx": 10, "id": "build_entity_store"},
        {"idx": 11, "id": "filter_entity_store"},
        {"idx": 41, "id": "assemble_metrics"}
    ]
    config["filter_entity_store.depends_on"] = ["build_entity_store", "historic_stage"]
    config["filter_entity_store.load_build_entity_store_current_run"] = True
    config["filter_entity_store.load_historic_stage_current_run"] = False
    config["historic_stage.fallback_dir"] = "data/in/historic"

    assert get_stage_dir_name(config, "assemble_metrics") == "41_assemble_metrics"
    assert get_stage_run_dir(config, run_dir, "assemble_metrics") == run_dir / "41_assemble_metrics"
    assert get_stage_dir_name(config, "unlisted_stage") == "unlisted_stage"

    inputs_dict = resolve_dependencies(config, run_dir, "filter_entity_store")

    assert "build_entity_store" in inputs_dict, "Missing current run dependency resolution."
    assert inputs_dict["build_entity_store"] == run_dir / "10_build_entity_store"

    assert "historic_stage" in inputs_dict, "Missing fallback run dependency resolution."
    assert inputs_dict["historic_stage"].as_posix() == "data/in/historic"


@patch("steps.utils_audit.export_step_audit_yaml")
@patch("steps.utils_audit.generate_txt_audit_step")
@patch("core.engine.get_duckdb_connection")
def test_GLOBAL_ARC_31_trigger_continuous_audits(
    mock_get_conn: MagicMock,
    mock_txt_audit: MagicMock,
    mock_yaml_audit: MagicMock,
    tmp_path: Path
) -> None:
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    mock_txt_audit.return_value = Path("dummy.txt")
    mock_yaml_audit.return_value = Path("dummy.yaml")

    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    exported_files = [Path("file1.parquet")]

    trigger_continuous_audits(config, run_dir, "build_entity_store", exported_files)

    mock_get_conn.assert_called_once_with(config, context_id="audit_build_entity_store")
    mock_txt_audit.assert_called_once_with(
        "test_run", Path("."), mock_conn, exported_files, dag_id="build_entity_store", config=config
    )
    mock_yaml_audit.assert_called_once_with(config, run_dir, "build_entity_store", exported_files)
    mock_conn.close.assert_called_once()