# tests/global_arc/utils_and_guardrails/test_REG_GEN_SRC_01_resolve_dependencies.py
# VERSION ID: 02

from config.settings import StrictConfig
from core.utils.utils_execution import (
    get_stage_dir_name,
    get_stage_run_dir,
    resolve_dependencies,
)
from tests.base_test import BaseGeoETLTest


class TestRegGenSrc01ResolveDependencies(BaseGeoETLTest):
    """[REG-GEN-SRC-01] Validates path resolution for current run (<idx:02d>_<id>) and fallback directories."""

    def test_REG_GEN_SRC_01_resolve_dependencies(self) -> None:
        config = StrictConfig()
        run_dir = self.tmp_path / "runs" / "test_run"

        config["dag.execution_order"] = [
            {"idx": 10, "id": "build_entity_store"},
            {"idx": 11, "id": "build_entity_clipped_store"},
            {"idx": 12, "id": "filter_entity_store"},
            {"idx": 40, "id": "compute_metrics"},
        ]
        config["filter_entity_store.depends_on"] = ["build_entity_clipped_store", "historic_stage"]
        config["filter_entity_store.load_build_entity_clipped_store_current_run"] = True
        config["filter_entity_store.load_historic_stage_current_run"] = False
        config["historic_stage.fallback_dir"] = "data/in/historic"

        assert get_stage_dir_name(config, "compute_metrics") == "40_compute_metrics"
        assert get_stage_run_dir(config, run_dir, "compute_metrics") == run_dir / "40_compute_metrics"
        assert get_stage_dir_name(config, "unlisted_stage") == "unlisted_stage"

        inputs_dict = resolve_dependencies(config, run_dir, "filter_entity_store")
        assert inputs_dict["build_entity_clipped_store"] == run_dir / "11_build_entity_clipped_store"
        assert inputs_dict["historic_stage"].as_posix() == "data/in/historic"