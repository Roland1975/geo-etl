# tests/global_arc/dag_dispatcher/test_GLOBAL_ARC_35_dag_fail_fast.py
# VERSION ID: 01

from unittest.mock import MagicMock, patch
import pytest

import main
from tests.base_test import BaseGeoETLTest
from tests.global_arc.dag_dispatcher.mixin_dag_dispatcher import DagDispatcherSuiteMixin


class TestGlobalArc35DagFailFast(DagDispatcherSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-27] & [GLOBAL-ARC-35] Validates Fail-Fast exception bubbling and spill cleanup in main.py."""

    def test_GLOBAL_ARC_35_dag_fail_fast_on_executor_error(self) -> None:
        config = self.prepare_in_memory_dag_config()

        with patch("main.CONFIG", config), \
             patch("main.freeze_run_artifacts"), \
             patch("main.clean_temp_spill") as mock_clean, \
             patch("importlib.import_module") as mock_import:

            mock_exec_module = MagicMock()
            mock_exec_module.run.side_effect = ValueError("[GLOBAL-ARC-27] Simulated Executor Crash")
            mock_import.return_value = mock_exec_module

            with pytest.raises(ValueError, match="Simulated Executor Crash"):
                main.main()

            mock_clean.assert_called_once()