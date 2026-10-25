# executors/base_executor.py
# VERSION ID: 10

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Any, List, Optional, Iterator, Tuple, Callable, Type, TypeVar
import duckdb

from config.settings import OVERTURE_SCHEMAS
from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import get_stage_run_dir, trigger_continuous_audits

logger = logging.getLogger(__name__)

P = TypeVar("P", bound=BaseProcessor)


class BaseExecutor:
    """
    [GLOBAL-ARC-31] & [REG-GEN-SRC-01] Base OOP Orchestrator for DAG Executors.
    Centralizes TOI lookup [GLOBAL-ARC-25], upstream file & schema discovery,
    managed DuckDB processor lifecycle [GLOBAL-ARC-23] [GLOBAL-ARC-27],
    multi-resolution concurrent worker orchestration [GLOBAL-ARC-42],
    throttled Parquet export [GLOBAL-ARC-43], Zero-Trust validation [GLOBAL-ARC-36],
    and continuous audits [TOOL-AUDIT-00].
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
            raise
        self.out_dir = get_stage_run_dir(self.config, self.run_dir, self.dag_id)
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def find_upstream_file(self, filename: str) -> Optional[Path]:
        for dep_dir in self.inputs_dict.values():
            candidate = dep_dir / filename
            if candidate.exists():
                return candidate
            if filename.endswith(".parquet") and not filename.endswith(f"_{self.toi_name}.parquet"):
                legacy = dep_dir / f"{filename[:-8]}_{self.toi_name}.parquet"
                if legacy.exists():
                    return legacy
        return None

    def get_active_schemas(self) -> List[str]:
        active: List[str] = []
        for s in OVERTURE_SCHEMAS:
            stage_key, global_key = f"{self.dag_id}.{s}", f"global.{s}"
            if stage_key in self.config:
                if bool(self.config[stage_key]):
                    active.append(s)
            elif global_key in self.config and bool(self.config[global_key]):
                active.append(s)
        return active

    def discover_upstream_schema_exprs(
        self, schemas: Optional[List[str]] = None, dep_id: str = "filter_entity_store"
    ) -> Dict[str, str]:
        """[GLOBAL-ARC-25] & [GLOBAL-ARC-31] Discovers upstream Parquet tables across active or specified schemas."""
        target_schemas = schemas if schemas is not None else self.get_active_schemas()
        dep_dir = self.inputs_dict[dep_id] if dep_id in self.inputs_dict else None
        exprs: Dict[str, str] = {}
        for schema in target_schemas:
            fname, legacy_fname = f"{schema}.parquet", f"{schema}_{self.toi_name}.parquet"
            if dep_dir is not None and (dep_dir / fname).exists():
                cand: Optional[Path] = dep_dir / fname
            elif dep_dir is not None and (dep_dir / legacy_fname).exists():
                cand = dep_dir / legacy_fname
            else:
                cand = self.find_upstream_file(fname)
            if cand is not None and cand.exists():
                exprs[schema] = f"read_parquet('{cand.as_posix()}')"
        return exprs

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
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical execution error in '{context_id}': {e}")
            raise e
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

    def export_and_validate(
        self,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        out_parquet: Path,
        contract: Dict[str, str],
        rule_tag: str = "[GLOBAL-ARC-36]",
        require_misc: bool = False,
        order_by: Optional[str] = None,
        strict_row_group: bool = False
    ) -> int:
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        raw_cnt = res[0] if res else 0
        count = int(raw_cnt) if isinstance(raw_cnt, (int, float)) else 0
        if bool(self.config["global.export_parquet"]):
            if strict_row_group or "global.parquet_row_group_size" in self.config:
                try:
                    rg_size = int(self.config["global.parquet_row_group_size"])
                except KeyError as e:
                    raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.") from e
                rg_clause = f", ROW_GROUP_SIZE {rg_size}"
            else:
                rg_clause = ""
            order_clause = f" ORDER BY {order_by}" if order_by else ""
            conn.execute(
                f"COPY (SELECT * FROM {table_name}{order_clause}) "
                f"TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD'{rg_clause})"
            )
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=require_misc, rule_tag=rule_tag)
        return count

    def finalize_audits(
        self,
        glob_pattern: str = "*.parquet",
        audit_fn: Optional[Callable[[Dict[str, Any], Path, str, List[Path]], None]] = None,
        files: Optional[List[Path]] = None
    ) -> None:
        exported_files = files if files is not None else sorted(self.out_dir.glob(glob_pattern))
        target_fn = audit_fn if audit_fn is not None else trigger_continuous_audits
        target_fn(self.config, self.run_dir, self.alias_name, exported_files)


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
            raise

    def iter_routing_profiles(self, sep: str = "_") -> Iterator[Tuple[Dict[str, Any], str, int, str]]:
        for profile in self.routing_profiles:
            try:
                mode, contour = str(profile["mode"]), int(profile["contour"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
                raise
            yield profile, mode, contour, f"{mode}{sep}{contour}m"

    def iso_filename(self, mode: str, contour: int) -> str:
        return f"isochrones_{mode}_{contour}m.parquet"

    def metrics_filename(self, mode: str, contour: int) -> str:
        return f"metrics_{mode}_{contour}m.parquet"