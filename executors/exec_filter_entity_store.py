# executors/exec_filter_entity_store.py

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class FilterEntityStoreExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [REG-FLT-SEM-01]
    Bi-Level Semantic Pruning, Quality Filtering & Vectorized Anti-Stacking Deduplication on Clipped Entities.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Semantic & Spatial Processing under stage '{self.dag_id}'.")
        self.require_config_keys(
            "dedup_h3_resolution", "global.h3_resolutions",
            "filter_entity_store_cfg_csv", "confidence", "global.export_parquet", "global.metric_crs",
        )
        dedup_res = int(self.config[f"{self.dag_id}.dedup_h3_resolution"])
        h3_resolutions = self.config["global.h3_resolutions"]
        export_pq = bool(self.config["global.export_parquet"])
        metric_crs = str(self.config["global.metric_crs"])

        contract = ParquetContractValidator.get_master_schema_contract(
            h3_resolutions, include_siblings=True, metric_crs=metric_crs
        )
        total_saved = 0
        exported_files: List[Path] = []

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = self.find_upstream_file(f"{schema}.parquet")
            if not local_in:
                logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
                continue

            table_name = f"out_filtered_{schema}"
            out_parquet = self.out_dir / f"{schema}.parquet"
            logger.info(f"Applying semantic and quality filters for: {schema}...")

            with self.managed_processor(SemanticFilteringProcessor, context_id=f"exec_flt_{schema}") as (conn, processor):
                if self.resolve_enabled_schema_row(processor.get_filter_cfg(), schema) is None:
                    continue
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')", table_name, theme, feature_type,
                    categories_filter=None, confidence_threshold=None,
                    building_min_area_m2=0.0, dedup_h3_resolution=dedup_res,
                )
                count = self.export_and_validate(
                    conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]",
                    require_misc=True, order_by="h3_cell ASC", strict_row_group=True,
                )
                logger.info(f"Successfully filtered {schema} -> \033[1;92m{count}\033[0m valid entries kept.")
                total_saved += count
                exported_files.append(out_parquet)

        if export_pq and exported_files:
            with self.managed_processor(SemanticFilteringProcessor, context_id=f"exec_audit_{self.dag_id}") as (_, proc_a):
                _, rep_txt = proc_a.generate_filter_2d_audit_report(self.out_dir, exported_files)
                logger.info(f"   📋 Generated 2D Semantic Cross-Matrix Report: {rep_txt.as_posix()}")

        logger.info(f"Semantic Filtering processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")
        self.finalize_audits(audit_fn=trigger_continuous_audits, files=exported_files if export_pq else None)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    FilterEntityStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
