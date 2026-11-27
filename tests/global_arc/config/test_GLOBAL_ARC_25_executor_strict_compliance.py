# tests/global_arc/config/test_GLOBAL_ARC_25_executor_strict_compliance.py

from unittest.mock import MagicMock, patch
import pytest

from config.settings import StrictConfig
from executors.exec_build_division_store import run as run_division_store
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25ExecutorStrictCompliance(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that DAG executors operate cleanly under StrictConfig without .get()."""

    @patch("executors.exec_build_division_store.trigger_continuous_audits")
    def test_GLOBAL_ARC_25_strict_config_compliance(
        self,
        mock_trigger_audits: MagicMock,
    ) -> None:
        config = StrictConfig(self.config)
        config["engine.mode"] = "memory"
        config["build_division_store.enabled"] = True
        config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
        config["global.toi_name"] = "test"
        config["global.export_parquet"] = False
        config["global.active_h3_resolution"] = 9
        config["build_division_store.point_fallback_buffer_m"] = 25.0

        inputs_dict = {"ingest_overture_transit": self.tmp_path / "ingest_overture_transit"}
        run_division_store(config, self.tmp_path, "build_division_store", inputs_dict)
        mock_trigger_audits.assert_called_once()
        assert mock_trigger_audits.call_args[0][2] == "build_division_store"

        missing_cfg = StrictConfig(config)
        del missing_cfg["build_division_store.point_fallback_buffer_m"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            run_division_store(missing_cfg, self.tmp_path, "build_division_store", inputs_dict)
