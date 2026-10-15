# tests/tool/test_TOOL_DEVEX_03_fetch.py
# VERSION ID: 07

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
    
    # Bascule sur la nouvelle nomenclature DAG et le dataset source
    config["alias_mapping.overture_release"] = "2026-08-19.0"
    config["alias_mapping.places_place"] = True
    config["alias_mapping.overture_source_dataset"] = "uccle_churchill"
    
    mock_load_config.return_value = config
    
    # Test 1: Fetch with default dataset (uccle_churchill)
    fetch_overture(dataset_override=None, fetch_all=False)
    assert mock_subprocess.call_count == 1, "Subprocess was not called with default configuration."
    args1 = mock_subprocess.call_args[0][0]
    assert "4.34,50.8,4.37,50.81" in args1, "Default bounding box coordinates were not injected."
    assert "uccle_churchill" in args1[9], "Target path lacks default dataset injection."
    assert "data/in/overture" in args1[9], "Target path lacks base directory injection."
    
    mock_subprocess.reset_mock()
    
    # Test 2: Fetch with overridden dataset (colfontaine_commune)
    fetch_overture(dataset_override="colfontaine_commune", fetch_all=False)
    assert mock_subprocess.call_count == 1, "Subprocess failed during override execution."
    args2 = mock_subprocess.call_args[0][0]
    assert "3.81,50.38,3.88,50.42" in args2, "Overridden bounding box coordinates were not injected."
    assert "colfontaine_commune" in args2[9], "Target path lacks overridden dataset injection."

    mock_subprocess.reset_mock()
    
    # Test 3: Fail-Fast on missing BBOX definition [GLOBAL-ARC-25]
    with pytest.raises(SystemExit):
        fetch_overture(dataset_override="unknown_toi", fetch_all=False)