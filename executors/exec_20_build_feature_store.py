# executors/exec_20_build_feature_store.py
# VERSION ID: 07

import logging
from pathlib import Path
from typing import Dict, Any, List, Tuple

from core.engine import get_duckdb_connection
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits, format_dual_docker_telemetry
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


class BuildFeatureStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-31] & [GLOBAL-ARC-42] Spatial Feature Store Generation (Node Schema).
    Builds multi-resolution Feature Stores ([8, 9, 10]) concurrently across isolated DuckDB connections.
    Pivots the architecture to a spatial primary key (h3_index) via flat vertical relations [GLOBAL-ARC-45].
    """
    def _discover_source_files(self) -> List[Tuple[str, str]]:
        active_schemas = set(self.get_active_schemas())
        discovered: List[Tuple[str, str]] = []

        for schema in OVERTURE_SCHEMAS:
            if active_schemas and schema not in active_schemas:
                continue

            other_longer_schemas = [s for s in OVERTURE_SCHEMAS if s != schema and s.startswith(f"{schema}_")]
            input_files = []
            for dep_dir in self.inputs_dict.values():
                candidates = [
                    c for c in dep_dir.glob(f"{schema}_*.parquet")
                    if not any(c.stem.startswith(f"{longer}_") for longer in other_longer_schemas)
                ]
                if candidates:
                    input_files.extend(candidates)
                    break

            if input_files:
                discovered.append((schema, input_files[0].as_posix()))

        return discovered

    def execute(self) -> None:
        logger.info(f"Starting Executor: Spatial Feature Store (Node Schema) under alias '{self.alias_name}'.")

        try:
            target_resolutions = self.config["global.h3_resolutions"]
            if not isinstance(target_resolutions, list) or not target_resolutions:
                raise ValueError("[GLOBAL-ARC-25] global.h3_resolutions must be a non-empty list.")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        discovered_sources = self._discover_source_files()
        contract = ParquetContractValidator.get_node_schema_contract()

        logger.info(
            f"   -> Processing {len(discovered_sources)} active schemas into Unified Spatial Node Schema "
            f"across {len(target_resolutions)} resolutions {target_resolutions} concurrently... | {format_dual_docker_telemetry()}"
        )

        def _process_resolution_batch(batch_res: List[int], chunk_id: int) -> None:
            res = int(batch_res[0])
            conn_worker = get_duckdb_connection(self.config, context_id=f"exec_fs_worker_{self.alias_name}_res{res}")
            worker_proc = FeatureStoreProcessor(conn_worker, config=self.config)
            try:
                source_tables: List[str] = []
                for schema, in_path in discovered_sources:
                    view_name = f"view_{schema}_res{res}"
                    conn_worker.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{in_path}')")
                    source_tables.append(view_name)

                out_table = f"out_feature_store_res{res}"
                out_file = self.out_dir / f"feature_store_res{res}_{self.toi_name}.parquet"

                logger.info(f"      -> [Worker {chunk_id}] Building Node Schema for Resolution {res}...")
                worker_proc.process_feature_store(
                    source_tables=source_tables,
                    output_table_name=out_table,
                    resolution=res,
                    target_conn=conn_worker
                )

                self.export_and_validate(
                    conn=conn_worker,
                    table_name=out_table,
                    out_parquet=out_file,
                    contract=contract,
                    rule_tag="[REG-H3-SCH-02]",
                    require_misc=False
                )
                if bool(self.config["global.export_parquet"]):
                    logger.info(
                        f"         [✔] Exported & Validated Spatial Feature Store: {out_file.name} | {format_dual_docker_telemetry()}"
                    )
            finally:
                conn_worker.close()

        conn_master = get_duckdb_connection(self.config, context_id=f"exec_fs_{self.alias_name}")
        master_proc = FeatureStoreProcessor(conn_master, config=self.config)
        try:
            master_proc.process_resolutions_concurrently(
                [int(r) for r in target_resolutions],
                _process_resolution_batch
            )
            self.finalize_audits(audit_fn=trigger_continuous_audits)
        except Exception as e:
            logger.error(f"Failed during Spatial Feature Store execution: {str(e)}")
            raise e
        finally:
            conn_master.close()

        logger.info("Spatial Feature Store successfully completed.")


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    BuildFeatureStoreExecutor(config, run_dir, alias_name, inputs_dict).execute()