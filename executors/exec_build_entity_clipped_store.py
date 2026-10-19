# executors/exec_build_entity_clipped_store.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict

from core.engine import get_duckdb_connection
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits

logger = logging.getLogger(__name__)


class BuildEntityClippedStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-10], [GLOBAL-ARC-22] & [GLOBAL-ARC-31]
    Physical H3 Cell Clipping Executor across 100% of active schemas.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Physical H3 Clipped Entity Store under stage '{self.dag_id}'.")
        try:
            h3_resolutions = self.config["global.h3_resolutions"]
            active_res = int(self.config["global.active_h3_resolution"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        contract = ParquetContractValidator.get_clipped_schema_contract(h3_resolutions)
        total_saved = 0

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = self.find_upstream_file(f"{schema}_{self.toi_name}.parquet")
            if not local_in:
                logger.warning(f"Source file for {schema} not found in upstream dependency. Skipping.")
                continue

            table_name = f"out_clipped_{schema}"
            out_parquet = self.out_dir / f"{schema}_{self.toi_name}.parquet"
            logger.info(f"Executing Physical H3 Clipping (Res {active_res}) for: {schema}...")

            conn = get_duckdb_connection(self.config, context_id=f"exec_clip_{schema}")
            processor = EntityClippedStoreProcessor(
                conn,
                h3_resolutions=h3_resolutions,
                active_h3_resolution=active_res,
                config=self.config
            )
            try:
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')",
                    table_name,
                    theme,
                    feature_type
                )
                count = self.export_and_validate(
                    conn,
                    table_name,
                    out_parquet,
                    contract,
                    "[REG-H3-SCH-01]",
                    require_misc=True
                )
                logger.info(
                    f"Successfully clipped {schema} -> \033[1;92m{count}\033[0m fragments saved. "
                    f"| {format_dual_docker_telemetry()}"
                )
                total_saved += count
            except Exception as e:
                logger.error(f"Critical execution error in Clipped Entity Store for '{schema}': {e}")
                raise e
            finally:
                processor.cleanup()
                conn.close()

        logger.info(
            f"Physical H3 Clipping concluded. Total fragments saved: \033[1;92m{total_saved}\033[0m."
        )
        self.finalize_audits(audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildEntityClippedStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()