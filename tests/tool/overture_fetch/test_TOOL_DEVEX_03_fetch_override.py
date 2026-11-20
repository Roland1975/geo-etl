# tests/tool/overture_fetch/test_TOOL_DEVEX_03_fetch_override.py
# VERSION ID: 02

import subprocess
from unittest.mock import MagicMock, patch
import pytest

from config.settings import OVERTURE_SCHEMAS, StrictConfig
from tests.base_test import BaseGeoETLTest
from tools.fetch_overture import fetch_overture


class TestToolDevex03FetchOverride(BaseGeoETLTest):
    """[TOOL-DEVEX-03] Validates Data Lake mode (fetch_all=True), Lean mode, and dataset overrides in fetch_overture."""

    @patch("subprocess.run")
    @patch("tools.fetch_overture.load_config")
    def test_TOOL_DEVEX_03_fetch_overture_override(
        self, mock_load_config: MagicMock, mock_subprocess: MagicMock
    ) -> None:
        config = StrictConfig()
        config["global.overture_base_dir"] = "data/in/overture"
        config["global.active_toi"] = "uccle_churchill"
        config["global.toi_uccle_churchill"] = [4.34, 50.80, 4.37, 50.81]
        config["global.toi_colfontaine_commune"] = [3.81, 50.38, 3.88, 50.42]
        config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
        config["ingest_overture_transit.places_place"] = True
        config["ingest_overture_transit.overture_source_dataset"] = "uccle_churchill"

        mock_load_config.return_value = config

        expected_all_count = len([s for s in OVERTURE_SCHEMAS if not s.startswith("transit_")])
        fetch_overture(dataset_override=None)
        assert mock_subprocess.call_count == expected_all_count
        mock_subprocess.reset_mock()

        fetch_overture(dataset_override=None, fetch_all=False)
        assert mock_subprocess.call_count == 1
        args1 = mock_subprocess.call_args[0][0]
        assert "4.34,50.8,4.37,50.81" in args1
        assert "uccle_churchill" in args1[9] and "data/in/overture" in args1[9]
        mock_subprocess.reset_mock()

        fetch_overture(dataset_override="colfontaine_commune", fetch_all=False)
        assert mock_subprocess.call_count == 1
        args2 = mock_subprocess.call_args[0][0]
        assert "3.81,50.38,3.88,50.42" in args2 and "colfontaine_commune" in args2[9]
        mock_subprocess.reset_mock()

        with pytest.raises(SystemExit):
            fetch_overture(dataset_override="unknown_toi", fetch_all=False)

        mock_subprocess.side_effect = subprocess.CalledProcessError(1, ["overturemaps"])
        with pytest.raises(SystemExit):
            fetch_overture(dataset_override="uccle_churchill", fetch_all=False)