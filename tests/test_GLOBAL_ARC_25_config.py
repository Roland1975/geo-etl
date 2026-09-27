# tests/test_GLOBAL_ARC_25_config.py
# VERSION ID: TGA29
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from steps.step_3 import run_step_3
from config.settings import StrictConfig, OVERTURE_SCHEMAS

@patch("steps.step_3.get_duckdb_connection")
@patch("pathlib.Path.glob")
def test_GLOBAL_ARC_25_strict_config_compliance(mock_glob: MagicMock, mock_conn: MagicMock, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-25] Strict Config Compliance.
    Validates that the execution wrapper complies with StrictConfig and forbids .get().
    Utilizes Pytest tmp_path to prevent artifact pollution in the project root.
    """
    config = StrictConfig()
    config["step_3.enabled"] = True
    config["step_3.input_dir"] = "dummy/input"
    config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
    config["global.toi_name"] = "test"
    config["step_3.prune_debris_area_m2"] = 1.0
    config["step_3.prune_debris_length_m"] = 0.1
    config["global.export_parquet"] = False
    
    # [GLOBAL-ARC-25] Explicitly providing the dependency to avoid unhandled KeyError
    config["step_1.h3_resolutions"] = [8, 9, 10]
    
    for schema in OVERTURE_SCHEMAS: config[f"step_3.{schema}"] = False
    config["step_3.addresses_address"] = True

    mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
    
    # The mock needs at least two elements to satisfy both ST_AsWKB and the DESCRIBE fetchone() hydration logic.
    mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]

    try:
        run_step_3(config, tmp_path)
    except AttributeError as e:
        if "get" in str(e): pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation: .get() method used.")
        raise e
    except KeyError as e:
        pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation: Unhandled missing config key accessed: {e}")