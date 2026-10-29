# tests/global_arc/dag_dispatcher/mixin_dag_dispatcher.py
# VERSION ID: 01

from typing import Dict, Any

from tests.base_test import BaseGeoETLTest


class DagDispatcherSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-35] & [GLOBAL-CFG-2] Shared helpers for in-memory DAG Dispatcher orchestration tests."""

    def prepare_in_memory_dag_config(self) -> Dict[str, Any]:
        self.config["global.export_parquet"] = False
        self.config["global.output_base_dir"] = self.tmp_path.as_posix()
        return self.config