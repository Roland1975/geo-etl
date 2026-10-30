# executors/base_executor.py
# VERSION ID: 13

from contextlib import contextmanager
import logging
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Type, TypeVar
import duckdb

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.utils.utils_execution import get_stage_run_dir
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
        self.alias_name = dag_id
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

    @contextmanager
    def managed_processor(
        self, proc_cls: Type[P], context_id: str, **proc_kwargs: Any
    ) -> Iterator[Tuple[duckdb.DuckDBPyConnection, P]]:
        """[GLOBAL-ARC-23], [GLOBAL-ARC-27] & [GLOBAL-ARC-31] Context manager for isolated DuckDB processor lifecycle."""
        conn = get_duckdb_connection(self.config, context_id=context_id)
        if "config" not in proc_kwargs:
            proc_kwargs["config"] = self.config
        processor: P = proc_cls(conn, **proc_kwargs)
        try:
            yield conn, processor
        finally:
            processor.cleanup()
            conn.close()

    def run_multi_resolution_workers(
        self,
        proc_cls: Type[P],
        resolutions: List[int],
        worker_body_fn: Callable[[duckdb.DuckDBPyConnection, P, int, int], None],
        master_proc: Optional[P] = None,
        context_prefix: Optional[str] = None
    ) -> None:
        """[GLOBAL-ARC-31] & [GLOBAL-ARC-42] Executes multi-resolution builds concurrently across worker connections."""
        pfx = context_prefix if context_prefix is not None else f"exec_worker_{self.dag_id}"

        def _worker(batch_res: List[int], chunk_id: int) -> None:
            res = int(batch_res[0])
            with self.managed_processor(proc_cls, context_id=f"{pfx}_res{res}") as (conn_w, proc_w):
                worker_body_fn(conn_w, proc_w, res, chunk_id)

        int_res = [int(r) for r in resolutions]
        if master_proc is not None and hasattr(master_proc, "process_resolutions_concurrently"):
            getattr(master_proc, "process_resolutions_concurrently")(int_res, _worker)
        else:
            with self.managed_processor(proc_cls, context_id=f"exec_master_{self.dag_id}") as (_, m_proc):
                getattr(m_proc, "process_resolutions_concurrently")(int_res, _worker)


class BaseRoutingExecutor(BaseExecutor):
    """[GLOBAL-ARC-31] & [REG-VAL-05] Specialized Base Class for Routing & Metrics Executors."""
    def __init__(self, config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
        super().__init__(config, run_dir, alias_name, inputs_dict)
        try:
            self.routing_profiles = self.config["global.routing_profiles"]
            if not isinstance(self.routing_profiles, list):
                raise ValueError("[GLOBAL-ARC-25] global.routing_profiles must be a valid list.")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in routing executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in routing executor initialization: {e}"
            ) from e

    def iter_routing_profiles(self, sep: str = "_") -> Iterator[Tuple[Dict[str, Any], str, int, str]]:
        for profile in self.routing_profiles:
            try:
                mode, contour = str(profile["mode"]), int(profile["contour"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
                raise KeyError(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}") from e
            yield profile, mode, contour, f"{mode}{sep}{contour}m"

    def iso_filename(self, mode: str, contour: int) -> str:
        return f"isochrones_{mode}_{contour}m.parquet"

    def metrics_filename(self, mode: str, contour: int) -> str:
        return f"metrics_{mode}_{contour}m.parquet"