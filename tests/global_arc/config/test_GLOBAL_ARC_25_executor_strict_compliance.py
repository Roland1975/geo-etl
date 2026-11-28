# tests/global_arc/config/test_GLOBAL_ARC_25_executor_strict_compliance.py

from unittest.mock import MagicMock, patch
import pytest

from config.settings import StrictConfig
from executors.exec_prep_origins_res11 import run as run_prep_origins
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25ExecutorStrictCompliance(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that DAG executors operate cleanly under StrictConfig without .get()."""

    @patch("executors.exec_prep_origins_res11.trigger_continuous_audits")
    def test_GLOBAL_ARC_25_strict_config_compliance(
        self,
        mock_trigger_audits: MagicMock,
    ) -> None:
        config = StrictConfig(self.config)
        config["engine.mode"] = "memory"
        config["prep_origins_res11.enabled"] = True
        config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
        config["global.toi_name"] = "test"
        config["global.export_parquet"] = False
        config["prep_origins_res11.max_offset_alert_m"] = 25.0

        inputs_dict = {"build_road_magnets_res12": self.tmp_path / "build_road_magnets_res12"}
        run_prep_origins(config, self.tmp_path, "prep_origins_res11", inputs_dict)
        mock_trigger_audits.assert_called_once()
        assert mock_trigger_audits.call_args[0][2] == "prep_origins_res11"

        missing_cfg = StrictConfig(config)
        del missing_cfg["prep_origins_res11.max_offset_alert_m"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            run_prep_origins(missing_cfg, self.tmp_path, "prep_origins_res11", inputs_dict)
