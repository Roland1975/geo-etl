# tests/test_GLOBAL_ARC_25_config.py
# VERSION ID: 07
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path
from config.settings import StrictConfig, OVERTURE_SCHEMAS
from steps.step_3 import run_step_3

@patch("steps.step_3.export_step_audit_yaml")
@patch("steps.step_3.generate_txt_audit_step")
@patch("pathlib.Path.glob")
@patch("steps.step_3.get_duckdb_connection")
def test_GLOBAL_ARC_25_strict_config_compliance(mock_conn: MagicMock, mock_glob: MagicMock, mock_txt_audit: MagicMock, mock_yaml_audit: MagicMock, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-25] Strict Config Compliance.
    Validates that the execution wrapper complies with StrictConfig and forbids .get().
    Utilizes Pytest tmp_path to prevent artifact pollution in the project root.
    QGIS dependencies are completely purged.
    """
    config = StrictConfig()
    
    # Injection stricte des clés requises par la nouvelle architecture d'audit
    config["engine.mode"] = "memory"
    config["step_3.enabled"] = True
    
    # [REG-GEN-SRC-01] Encapsulated routing simulation (No input_dir mutation)
    config["step_3.load_step_2_current_run"] = False
    config["step_3.in_fallback_dir"] = "dummy/input"
    
    config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
    config["global.toi_name"] = "test"
    config["step_3.prune_debris_area_m2"] = 1.0
    config["step_3.prune_debris_length_m"] = 0.1
    config["global.export_parquet"] = False
    config["ui_portal.sample_size"] = 15
    config["global.max_threads"] = 4
    
    # [GLOBAL-ARC-25] Cross-step configuration variables are mapped natively to global
    config["global.h3_resolutions"] = [8, 9, 10]
    config["step_3.target_resolutions"] = [9, 10]
    
    for schema in OVERTURE_SCHEMAS:
        config[f"step_3.{schema}"] = False
    config["step_3.addresses_address"] = True
    
    mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
    
    # The mock needs at least two elements to satisfy both ST_AsWKB and the DESCRIBE fetchone() hydration logic.
    mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]
    
    run_step_3(config, tmp_path)