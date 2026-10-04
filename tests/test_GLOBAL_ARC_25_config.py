# tests/test_GLOBAL_ARC_25_config.py
# VERSION ID: 04
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from steps.step_3 import run_step_3
from config.settings import StrictConfig, OVERTURE_SCHEMAS, load_config

def test_GLOBAL_ARC_25_fragmented_load(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-25] Strict Config Compliance.
    Validates that load_config correctly reads, sequentially merges, 
    and flattens multiple INI fragments into a single StrictConfig.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    
    # Create mock INI fragments
    (ini_dir / "00_global.ini").write_text("[global]\ntoi_name = fragment_test\nexport_parquet = True\n")
    (ini_dir / "01_step_0.ini").write_text("[step_0]\nenabled = True\n")
    
    with patch("config.settings.Path") as mock_path:
        # Hijack the Path resolution in load_config to point to our temp dir
        mock_path.return_value.parent = tmp_path
        
        config = load_config(ini_dir_name="ini")
        
        # Verify flat dot-notation mapping across fragments
        assert config["global.toi_name"] == "fragment_test", "Failed to parse 00_global.ini"
        assert config["global.export_parquet"] is True, "Failed to parse boolean in 00_global.ini"
        assert config["step_0.enabled"] is True, "Failed to parse boolean in 01_step_0.ini"

def test_GLOBAL_CFG_1_inline_comments_parsing(tmp_path: Path) -> None:
    """
    [GLOBAL-CFG-1] Dynamic Configuration Mapping & Robust Boolean Parsing.
    Validates that inline comments (using ';' or '#') are correctly handled,
    even if the user forgets to put a space before the comment delimiter.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    
    # Mock INI fragment with heavy inline commenting AND missing spaces
    mock_ini_content = """[step_x]
active = False ; This is a comment with space
mode = True#Comment without space
broken = False;Administrative boundaries (Lines).
threshold = 15.5 ; Numerical comment
"""
    (ini_dir / "01_test.ini").write_text(mock_ini_content)
    
    with patch("config.settings.Path") as mock_path:
        mock_path.return_value.parent = tmp_path
        config = load_config(ini_dir_name="ini")
        
        # Assertions to guarantee the values are strictly typed and free of trailing comments
        assert config["step_x.active"] is False, "Standard inline comment failed."
        assert config["step_x.mode"] is True, "Missing space before '#' failed to parse as True."
        assert config["step_x.broken"] is False, "Missing space before ';' failed to parse as False."
        assert config["step_x.threshold"] == 15.5, "Numerical string parsing failed due to comment."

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
    config["ui_qgis.sample_size"] = 10
    
    # [GLOBAL-ARC-25] Explicitly providing the dependency to avoid unhandled KeyError
    config["step_1.h3_resolutions"] = [8, 9, 10]
    config["step_3.target_resolutions"] = [9, 10]
    
    for schema in OVERTURE_SCHEMAS: 
        config[f"step_3.{schema}"] = False
    config["step_3.addresses_address"] = True

    mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
    
    # The mock needs at least two elements to satisfy both ST_AsWKB and the DESCRIBE fetchone() hydration logic.
    mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]

    try:
        run_step_3(config, tmp_path)
    except AttributeError as e:
        if "get" in str(e): 
            pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation: .get() method used.")
        raise e
    except KeyError as e:
        pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation: Unhandled missing config key accessed: {e}")