# tests/test_TOOL_DEVEX_03_fetch.py
# VERSION ID: 04

import pytest
from unittest.mock import patch, MagicMock
from tools.fetch_overture import fetch_overture
from config.settings import StrictConfig

@patch("subprocess.run")
@patch("tools.fetch_overture.load_config")
def test_TOOL_DEVEX_03_fetch_overture_override(mock_load_config: MagicMock, mock_subprocess: MagicMock) -> None:
    """
    [TOOL-DEVEX-03] Validates the Overture fetch script correctly reads the TOI registry
    and processes overrides dynamically without failing.
    """
    config = StrictConfig()
    config["global.overture_base_dir"] = "data/in/overture"
    config["global.active_toi"] = "uccle_churchill"
    config["global.toi_uccle_churchill"] = [4.34, 50.80, 4.37, 50.81]
    config["global.toi_colfontaine_commune"] = [3.81, 50.38, 3.88, 50.42]
    
    # Bascule sur la nouvelle nomenclature DAG
    config["alias_mapping.overture_release"] = "2026-08-19.0"
    config["alias_mapping.places_place"] = True
    
    mock_load_config.return_value = config
    
    # Test 1: Fetch with default TOI
    fetch_overture(toi_override=None)
    assert mock_subprocess.call_count == 1, "Subprocess was not called with default configuration."
    args1 = mock_subprocess.call_args[0][0]
    assert "4.34,50.8,4.37,50.81" in args1, "Default bounding box coordinates were not injected."
    assert "uccle_churchill" in args1[9], "Target path lacks default TOI injection."
    assert "data/in/overture" in args1[9], "Target path lacks base directory injection."
    
    mock_subprocess.reset_mock()
    
    # Test 2: Fetch with overridden TOI
    fetch_overture(toi_override="colfontaine_commune")
    assert mock_subprocess.call_count == 1, "Subprocess failed during override execution."
    args2 = mock_subprocess.call_args[0][0]
    assert "3.81,50.38,3.88,50.42" in args2, "Overridden bounding box coordinates were not injected."
    assert "colfontaine_commune" in args2[9], "Target path lacks overridden TOI injection."

    mock_subprocess.reset_mock()
    
    # Test 3: Fail-Fast on missing TOI definition [GLOBAL-ARC-25]
    with pytest.raises(SystemExit):
        fetch_overture(toi_override="unknown_toi")