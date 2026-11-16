# executors/exec_build_entity_clipped_store.py
# VERSION ID: 06

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildEntityClippedStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-10], [GLOBAL-ARC-22], [GLOBAL-ARC-31],
    [GLOBAL-ARC-42], [GLOBAL-ARC-43], [GLOBAL-ARC-44] & [GLOBAL-ARC-48]
    Physical H3 Cell Clipping Executor across 100% of active schemas using Spawn Multi-Processing
    and Zero-RAM virtual VIEW streaming.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Physical H3 Clipped Entity Store under stage '{self.dag_id}'.")
        try:
            h3_resolutions = self.config["global.h3_resolutions"]
            active_res = int(self.config["global.active_h3_resolution"])
            _ = str(self.config[f"{self.dag_id}.entity_cfg_csv"])
            export_pq = bool(self.config["global.export_parquet"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}"
            ) from e

        contract = ParquetContractValidator.get_clipped_schema_contract(h3_resolutions)
        total_saved = 0
        exported_files: List[Path] = []

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = self.find_upstream_file(f"{schema}.parquet")
            if not local_in:
                logger.warning(f"Source file for {schema} not found in upstream dependency. Skipping.")
                continue

            table_name = f"out_clipped_{schema}"
            out_parquet = self.out_dir / f"{schema}.parquet"
            logger.info(f"Executing Physical H3 Clipping (Res {active_res}) for: {schema}...")

            with self.managed_processor(
                EntityClippedStoreProcessor,
                context_id=f"exec_clip_{schema}",
                h3_resolutions=h3_resolutions,
                active_h3_resolution=active_res
            ) as (conn, processor):
                row_cfg = processor.get_clipped_cfg().get(schema, {})
                if row_cfg and str(row_cfg.get("enabled", "true")).strip().lower() == "false":
                    logger.info(f"   -> Skipping '{schema}' (disabled via entity_cfg_csv override).")
                    continue
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')", table_name, theme, feature_type, stream_view=True
                )
                count = self.export_and_validate(
                    conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]", require_misc=True, strict_row_group=True
                )
                logger.info(
                    f"Successfully clipped {schema} -> \033[1;92m{count}\033[0m fragments saved. "
                    f"| {format_dual_docker_telemetry()}"
                )
                total_saved += count
                exported_files.append(out_parquet)

        if export_pq and exported_files:
            with self.managed_processor(EntityClippedStoreProcessor, context_id=f"exec_audit_{self.dag_id}") as (_, proc_a):
                _, rep_txt = proc_a.generate_clipped_audit_report(self.out_dir, exported_files)
                logger.info(f"   📋 Generated Clipped H3 Fragmentation Report: {rep_txt.as_posix()}")

        logger.info(f"Physical H3 Clipping concluded. Total fragments saved: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(audit_fn=trigger_continuous_audits, files=exported_files if export_pq else None)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildEntityClippedStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
