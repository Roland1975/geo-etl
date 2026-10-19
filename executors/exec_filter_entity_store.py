# executors/exec_filter_entity_store.py
# VERSION ID: 09

import logging
from pathlib import Path
from typing import Dict, Any

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from steps.utils_execution import trigger_continuous_audits, format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class FilterEntityStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [REG-FLT-SEM-01]
    Bi-Level Semantic Pruning, Quality Filtering & Vectorized Anti-Stacking Deduplication on Clipped Entities.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Semantic & Spatial Processing under stage '{self.dag_id}'.")
        try:
            dedup_res = int(self.config[f"{self.dag_id}.dedup_h3_resolution"])
            h3_resolutions = self.config["global.h3_resolutions"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise

        contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=True)
        total_saved = 0

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = self.find_upstream_file(f"{schema}_{self.toi_name}.parquet")
            if not local_in:
                logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
                continue

            try:
                cat_filter = self.config[f"{self.dag_id}.{schema}_filter_values"]
                if not isinstance(cat_filter, list):
                    raise TypeError(f"{self.dag_id}.{schema}_filter_values must be a list.")
                confidence = float(self.config[f"{self.dag_id}.confidence"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Missing required semantic configuration for active schema {schema}: {e}")
                raise

            table_name = f"out_filtered_{schema}"
            out_parquet = self.out_dir / f"{schema}_{self.toi_name}.parquet"
            logger.info(f"Applying semantic and quality filters for: {schema}...")

            conn = get_duckdb_connection(self.config, context_id=f"exec_flt_{schema}")
            processor = SemanticFilteringProcessor(conn, config=self.config)
            try:
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')",
                    table_name,
                    theme,
                    feature_type,
                    cat_filter,
                    confidence,
                    0.0,
                    dedup_res
                )
                count = self.export_and_validate(conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]", require_misc=True)
                logger.info(f"Successfully filtered {schema} -> \033[1;92m{count}\033[0m valid entries kept. | {format_dual_docker_telemetry()}")
                total_saved += count
            except Exception as e:
                logger.error(f"Critical execution error in Semantic Filtering for '{schema}': {e}")
                raise e
            finally:
                conn.close()

        logger.info(f"Semantic Filtering processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")
        self.finalize_audits(audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    FilterEntityStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()