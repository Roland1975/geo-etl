# executors/exec_filter_entity_store.py
# VERSION ID: 15

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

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
            _ = str(self.config[f"{self.dag_id}.filter_cfg_csv"])
            export_pq = bool(self.config["global.export_parquet"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}"
            ) from e

        contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=True)
        total_saved = 0
        exported_files: List[Path] = []

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = self.find_upstream_file(f"{schema}.parquet")
            if not local_in:
                logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
                continue

            try:
                cat_filter = self.config[f"{self.dag_id}.{schema}_filter_values"]
                if not isinstance(cat_filter, list):
                    raise TypeError(f"[GLOBAL-ARC-25] {self.dag_id}.{schema}_filter_values must be a list.")
                _ = float(self.config[f"{self.dag_id}.confidence"])
            except KeyError as e:
                logger.error(f"[GLOBAL-ARC-25] Missing required semantic configuration for active schema {schema}: {e}")
                raise KeyError(
                    f"[GLOBAL-ARC-25] Missing required semantic configuration for active schema {schema}: {e}"
                ) from e

            table_name = f"out_filtered_{schema}"
            out_parquet = self.out_dir / f"{schema}.parquet"
            logger.info(f"Applying semantic and quality filters for: {schema}...")

            with self.managed_processor(SemanticFilteringProcessor, context_id=f"exec_flt_{schema}") as (conn, processor):
                row_cfg = processor.get_filter_cfg().get(schema, {})
                if row_cfg and str(row_cfg.get("enabled", "true")).strip().lower() == "false":
                    logger.info(f"   -> Skipping '{schema}' (disabled via filter_cfg_csv override).")
                    continue
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')", table_name, theme, feature_type,
                    categories_filter=None, confidence_threshold=None,
                    building_min_area_m2=0.0, dedup_h3_resolution=dedup_res,
                )
                count = self.export_and_validate(
                    conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]", require_misc=True, strict_row_group=True
                )
                logger.info(f"Successfully filtered {schema} -> \033[1;92m{count}\033[0m valid entries kept. | {format_dual_docker_telemetry()}")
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
