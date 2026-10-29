# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_35_dag_orchestration.py
# VERSION ID: 01

import re
from unittest.mock import MagicMock, patch

import main
from tests.base_test import BaseGeoETLTest
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin


class TestGlobalArc35DagOrchestration(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-35] Validates that main.py iterates through dag.execution_order and stamps full ISO run ID."""

    def test_GLOBAL_ARC_35_dag_orchestration_success_in_memory(self) -> None:
        config = self.prepare_in_memory_dag_config()

        with patch("main.CONFIG", config), \
             patch("main.freeze_run_artifacts") as mock_freeze, \
             patch("main.clean_temp_spill") as mock_clean, \
             patch("importlib.import_module") as mock_import:

            mock_exec_module = MagicMock()
            mock_import.return_value = mock_exec_module

            main.main()

            mock_freeze.assert_called_once()
            frozen_run_dir = mock_freeze.call_args[0][0]
            assert re.match(r"^ISO_\d{8}T\d{6}_2026-10-21\.0_overture_test_toi$", frozen_run_dir.name)
            mock_clean.assert_called_once()
            assert mock_exec_module.run.call_count == len(config["dag.execution_order"])