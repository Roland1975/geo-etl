# tests/global_arc/config/test_GLOBAL_ARC_25_executor_strict_compliance.py
# VERSION ID: 01

from unittest.mock import MagicMock, patch

from config.settings import OVERTURE_SCHEMAS, StrictConfig
from executors.exec_build_feature_store import run as run_feature_store
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25ExecutorStrictCompliance(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that DAG executors operate cleanly under StrictConfig without .get()."""

    @patch("executors.exec_build_feature_store.trigger_continuous_audits")
    @patch("pathlib.Path.glob")
    @patch("executors.base_executor.get_duckdb_connection")
    def test_GLOBAL_ARC_25_strict_config_compliance(
        self,
        mock_conn: MagicMock,
        mock_glob: MagicMock,
        mock_trigger_audits: MagicMock,
    ) -> None:
        config = StrictConfig()
        config["engine.mode"] = "memory"
        config["build_feature_store.enabled"] = True
        config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
        config["global.toi_name"] = "test"
        config["global.export_parquet"] = False
        config["global.max_threads"] = 4
        config["global.h3_resolutions"] = [8, 9, 10]
        config["global.active_h3_resolution"] = 9
        config["global.cube_theme_dimensions"] = {
            "addresses_address": ["misc.postcode", "misc.street"]
        }
        config["build_feature_store.target_resolutions"] = [9, 10]

        for schema in OVERTURE_SCHEMAS:
            config[f"build_feature_store.{schema}"] = False
        config["build_feature_store.addresses_address"] = True

        mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
        mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]

        inputs_dict = {"filter_entity_store": self.tmp_path / "filter_entity_store"}
        run_feature_store(config, self.tmp_path, "build_feature_store", inputs_dict)