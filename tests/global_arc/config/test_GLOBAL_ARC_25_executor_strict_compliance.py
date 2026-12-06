# tests/global_arc/config/test_GLOBAL_ARC_25_executor_strict_compliance.py

from unittest.mock import MagicMock, patch
import pytest

from config.settings import StrictConfig
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25ExecutorStrictCompliance(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that DAG executors operate cleanly under StrictConfig without .get()."""

    @patch("executors.exec_prep_targets_0d_point.trigger_continuous_audits")
    def test_GLOBAL_ARC_25_strict_config_compliance(
        self,
        mock_trigger_audits: MagicMock,
    ) -> None:
        config = StrictConfig(self.config)
        config["engine.mode"] = "memory"
        config["prep_targets_0d_point.enabled"] = True
        config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
        config["global.toi_name"] = "test"
        config["global.export_parquet"] = False
        config["global.overture_base_dir"] = (self.tmp_path / "ov_empty").as_posix()
        config["prep_targets_0d_point.enable_sovereign_hygiene_filter"] = True

        inputs_dict = {"build_pyramid_poles_nms": self.tmp_path / "build_pyramid_poles_nms"}
        run_prep_targets_0d(config, self.tmp_path, "prep_targets_0d_point", inputs_dict)
        mock_trigger_audits.assert_called_once()
        assert mock_trigger_audits.call_args[0][2] == "prep_targets_0d_point"

        missing_cfg = StrictConfig(config)
        del missing_cfg["prep_targets_0d_point.enable_sovereign_hygiene_filter"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            run_prep_targets_0d(missing_cfg, self.tmp_path, "prep_targets_0d_point", inputs_dict)
