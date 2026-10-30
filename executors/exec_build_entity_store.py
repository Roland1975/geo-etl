# executors/exec_build_entity_store.py
# VERSION ID: 14

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildEntityStoreExecutor(BaseExecutor):
    """
    [DAG-ARCHITECTURE], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [GLOBAL-ARC-48]
    Spatial Anchoring, Master C++ Clipping/Reprojection/Simplification & Spawn Multi-Process H3 Indexing.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Spatial Indexing & H3 Polyfill under stage '{self.dag_id}'.")
        try:
            toi_bbox = self.config["global.toi"]
            h3_resolutions = self.config["global.h3_resolutions"]
            segmentize_step_m = float(self.config["global.segmentize_step_m"])
            bldg_min_area = float(self.config[f"{self.dag_id}.building_min_area_m2"])
            simplify_tol = float(self.config[f"{self.dag_id}.simplify_tolerance_m"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}"
            ) from e

        contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=False)
        total_saved = 0

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = (
                self.find_upstream_file(f"{schema}.parquet")
                or self.find_upstream_file(f"raw_{schema}.parquet")
                or self.find_upstream_file(f"raw_{schema}_{self.toi_name}.parquet")
            )
            if not local_in:
                logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
                continue

            table_name = f"out_master_{schema}"
            out_parquet = self.out_dir / f"{schema}.parquet"
            logger.info(f"Executing H3 Indexing & Geometry processing for: {schema}...")

            with self.managed_processor(
                SpatialIndexingProcessor,
                context_id=f"exec_idx_{schema}",
                toi_bbox=toi_bbox,
                h3_resolutions=h3_resolutions,
                segmentize_step_m=segmentize_step_m,
                building_min_area_m2=bldg_min_area,
                simplify_tolerance_m=simplify_tol
            ) as (conn, processor):
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')", table_name, theme, feature_type, stream_view=True
                )
                count = self.export_and_validate(
                    conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]", require_misc=True, strict_row_group=True
                )
                logger.info(f"Successfully processed {schema} -> \033[1;92m{count}\033[0m entries saved. | {format_dual_docker_telemetry()}")
                total_saved += count

        logger.info(f"Spatial Indexing processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildEntityStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()