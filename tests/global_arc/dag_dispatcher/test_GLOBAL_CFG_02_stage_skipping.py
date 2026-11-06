# tests/global_arc/dag_dispatcher/test_GLOBAL_CFG_02_stage_skipping.py
# VERSION ID: 03

from unittest.mock import MagicMock, patch

import main
from tests.base_test import BaseGeoETLTest
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin


class TestGlobalCfg02StageSkipping(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-CFG-2] Validates that disabled DAG stages (<id>.enabled = False) are skipped by main.py."""

    def test_GLOBAL_CFG_02_granular_stage_skipping(self) -> None:
        config = self.prepare_in_memory_dag_config()
        config["build_division_store.enabled"] = False
        config["compute_tt_matrix_res12.enabled"] = False

        executed_ids = []

        with patch("main.CONFIG", config), \
             patch("main.freeze_run_artifacts"), \
             patch("main.clean_temp_spill"), \
             patch("importlib.import_module") as mock_import:

            mock_exec_module = MagicMock()
            mock_exec_module.run.side_effect = lambda cfg, r_dir, dag_id, in_dict: executed_ids.append(dag_id)
            mock_import.return_value = mock_exec_module

            main.main()

        assert len(executed_ids) == len(config["dag.execution_order"]) - 2
        assert "build_division_store" not in executed_ids
        assert "compute_tt_matrix_res12" not in executed_ids
