# executors/base_executor.py

from contextlib import contextmanager
import logging
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple, Type, TypeVar
import duckdb

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.execution.exec_overture_locks import resolve_active_overture_release, resolve_overture_manifest_path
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

    def resolve_optional_overture_v3_routing_path(
        self, artifact_filename: str = "ov_origins_res11.parquet"
    ) -> Optional[Path]:
        """[GLOBAL-ARC-31] [REG-DL-03] [REG-VAL-12] Resolves an optional Overture v3 derived/routing artifact path without raising when unpromoted."""
        ov_base = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        ov_rel_raw = str(self.config["global.overture_release"]).strip().strip('"').strip("'")
        has_man = "global.overture_manifest_path" in self.config
        can_resolve = (
            ov_rel_raw.lower() != "active"
            or (has_man and resolve_overture_manifest_path(self.config).is_file())
            or (ov_base / "active").is_symlink()
        )
        ov_rel = resolve_active_overture_release(self.config) if can_resolve else ""
        if ov_rel:
            ov_ds = str(self.config["global.overture_source_dataset"]).strip().strip('"').strip("'")
            act_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
            ds_entry: Optional[Dict[str, Any]] = None if has_man else {}
            for cand_ds in dict.fromkeys(c for c in (ov_ds, act_toi) if c):
                try:
                    derived_root = resolve_overture_derived_root(
                        self.config, release=ov_rel, dataset=cand_ds, ds_entry=ds_entry
                    )
                except FileNotFoundError:
                    continue
                cand_p = derived_root / "routing" / artifact_filename
                if cand_p.is_file():
                    return cand_p
        return None