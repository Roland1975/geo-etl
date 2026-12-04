# executors/base_executor.py

from contextlib import contextmanager
import logging
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple, Type, TypeVar
import duckdb

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.utils.utils_execution import get_stage_run_dir, heartbeat_monitor
from executors.mixins.base_executor import ExportAndAuditMixin, UpstreamDiscoveryMixin

logger = logging.getLogger(__name__)

P = TypeVar("P", bound=BaseProcessor)


class BaseExecutor(UpstreamDiscoveryMixin, ExportAndAuditMixin):
    """
    [GLOBAL-ARC-31] & [REG-GEN-SRC-01] Base OOP Orchestrator for DAG Executors inheriting
    UpstreamDiscoveryMixin and ExportAndAuditMixin.
    """
    def __init__(self, config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
        self.config = config
        self.run_dir = run_dir
        self.dag_id = dag_id
        self.inputs_dict = inputs_dict
        try:
            self.toi_name = str(self.config["global.toi_name"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}"
            ) from e
        self.out_dir = get_stage_run_dir(self.config, self.run_dir, self.dag_id)
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def resolve_workspace_root(self) -> Path:
        """[GLOBAL-ARC-52] Resolves workspace root from partitioned (data/runs/<dag>/<run>) or flat (data/runs/<run>) run_dir."""
        if (
            len(self.run_dir.parents) >= 4
            and self.run_dir.parents[1].name == "runs"
            and self.run_dir.parents[2].name == "data"
        ):
            return self.run_dir.parents[3]
        if len(self.run_dir.parents) >= 3:
            return self.run_dir.parents[2]
        return Path(".")

    def require_config_keys(self, *keys: str) -> None:
        """[GLOBAL-ARC-25] Fail-Fast pre-flight check asserting mandatory configuration keys exist."""
        try:
            for k in keys:
                _ = self.config[k if "." in k else f"{self.dag_id}.{k}"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

    @contextmanager
    def managed_processor(
        self, proc_cls: Type[P], context_id: str, **proc_kwargs: Any
    ) -> Iterator[Tuple[duckdb.DuckDBPyConnection, P]]:
        """[GLOBAL-ARC-23], [GLOBAL-ARC-27] & [GLOBAL-ARC-31] Context manager for isolated DuckDB processor lifecycle."""
        conn = get_duckdb_connection(self.config, context_id=context_id)
        if "config" not in proc_kwargs:
            proc_kwargs["config"] = self.config
        processor: Optional[P] = None
        try:
            processor = proc_cls(conn, **proc_kwargs)
            with heartbeat_monitor(context_id, self.dag_id, run_dir=self.run_dir):
                yield conn, processor
        finally:
            try:
                if processor is not None:
                    processor.cleanup()
            finally:
                conn.close()