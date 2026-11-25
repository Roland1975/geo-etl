# tests/global_arc/dag_dispatcher/mixin_dag_dispatcher.py

from contextlib import contextmanager
import importlib
import logging
from typing import Any, Dict, Iterator
from unittest.mock import MagicMock, patch

from core.utils.logging.parquet_telemetry_sink import ParquetRunEventHandler, _SINK_STATE
from tests.base_test import BaseGeoETLTest


class DagDispatcherSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-35] & [GLOBAL-CFG-2] Shared helpers for in-memory DAG Dispatcher orchestration tests."""

    def prepare_in_memory_dag_config(self) -> Dict[str, Any]:
        self.config["global.export_parquet"] = False
        self.config["global.output_base_dir"] = self.tmp_path.as_posix()
        self.config["global.valhalla_tiles_base_dir"] = (self.tmp_path / "valhalla_tiles").as_posix()
        self.config["global.overture_base_dir"] = (self.tmp_path / "overture").as_posix()
        return self.config

    @contextmanager
    def patch_dag_executor_import(self, mock_exec_module: MagicMock) -> Iterator[MagicMock]:
        """Patches the DAG executor import target hermetically and cleans up root_logger handlers."""
        real_import = importlib.import_module
        try:
            with (
                patch("main.verify_infra_preflight", return_value={"graph_hash": "mock"}),
                patch("main.verify_overture_preflight", return_value={"checked": True}),
                patch(
                    "core.utils.dag.dag_dispatcher_runner.importlib.import_module",
                    side_effect=lambda name, package=None: (
                        mock_exec_module if str(name).startswith("executors.") else real_import(name, package)
                    ),
                ) as mock_import,
            ):
                yield mock_import
        finally:
            root_logger = logging.getLogger()
            for h in list(root_logger.handlers):
                if isinstance(h, (logging.FileHandler, ParquetRunEventHandler)):
                    root_logger.removeHandler(h)
                    h.close()
            _SINK_STATE["run_dir"] = None