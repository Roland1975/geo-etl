# tests/global_arc/test_GLOBAL_ARC_25_config.py
# VERSION ID: 11
from unittest.mock import patch, MagicMock
from pathlib import Path
from config.settings import StrictConfig, OVERTURE_SCHEMAS
from executors.exec_build_feature_store import run as run_feature_store


@patch("executors.exec_build_feature_store.trigger_continuous_audits")
@patch("pathlib.Path.glob")
@patch("executors.exec_build_feature_store.get_duckdb_connection")
def test_GLOBAL_ARC_25_strict_config_compliance(
    mock_conn: MagicMock,
    mock_glob: MagicMock,
    mock_trigger_audits: MagicMock,
    tmp_path: Path
) -> None:
    """
    [GLOBAL-ARC-25] Strict Config Compliance.
    Validates that the DAG executor complies with StrictConfig and forbids .get().
    """
    config = StrictConfig()

    config["engine.mode"] = "memory"
    config["build_feature_store.enabled"] = True

    config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
    config["global.toi_name"] = "test"
    config["global.export_parquet"] = False
    config["global.max_threads"] = 4

    config["global.h3_resolutions"] = [8, 9, 10]
    config["build_feature_store.target_resolutions"] = [9, 10]

    for schema in OVERTURE_SCHEMAS:
        config[f"build_feature_store.{schema}"] = False
    config["build_feature_store.addresses_address"] = True

    mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
    mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]

    inputs_dict = {"filter_entity_store": tmp_path / "filter_entity_store"}

    run_feature_store(config, tmp_path, "build_feature_store", inputs_dict)