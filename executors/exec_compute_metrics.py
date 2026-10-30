# executors/exec_compute_metrics.py
# VERSION ID: 23

import logging
from pathlib import Path
from typing import Any, Dict

from core.logic_compute_metrics import MetricsComputeProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class ComputeMetricsExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-42], [GLOBAL-ARC-44] & [GLOBAL-ARC-45]
    Unified Map-Reduce Scalar Accessibility Metrics Executor (Stage 40).
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Map-Reduce Scalar Accessibility Metrics under stage '{self.dag_id}'.")
        try:
            included_schemas = self.config[f"{self.dag_id}.included_schemas"]
            if not isinstance(included_schemas, list):
                raise TypeError(f"[GLOBAL-ARC-25] {self.dag_id}.included_schemas must be a list.")
            default_res = int(self.config["global.active_h3_resolution"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}") from e

        contract = ParquetContractValidator.get_metrics_schema_contract()

        for profile, costing, contour, task_label in self.iter_routing_profiles(sep="_"):
            target_res = int(profile["target_res"]) if "target_res" in profile else default_res
            fs_file = self.find_upstream_file(f"feature_store_res{target_res}.parquet")
            matrix_file = self.find_upstream_file(self.iso_filename(costing, contour))

            if not matrix_file:
                logger.warning(f"Isochrone matrix missing for {task_label} in upstream dependencies. Skipping.")
                continue
            if not fs_file:
                logger.warning(f"Feature Store missing for target_res={target_res} in upstream dependencies. Skipping.")
                continue

            logger.info(f"Computing & Assembling Accessibility Metrics for {task_label} (Target Res {target_res})...")
            out_table = f"out_metrics_{task_label.replace('-', '_')}"
            out_parquet = self.out_dir / self.metrics_filename(costing, contour)

            with self.managed_processor(MetricsComputeProcessor, context_id=f"exec_metrics_{task_label}") as (conn, processor):
                processor.process_metrics(
                    matrix_expr=f"read_parquet('{matrix_file.as_posix()}')",
                    fs_expr=f"read_parquet('{fs_file.as_posix()}')",
                    output_table_name=out_table
                )
                count = self.export_and_validate(
                    conn=conn, table_name=out_table, out_parquet=out_parquet, contract=contract,
                    rule_tag="[GLOBAL-ARC-36]", require_misc=False, order_by="origin_h3_cell", strict_row_group=True
                )
                logger.info(f"Successfully computed metrics for {task_label} -> \033[1;92m{count}\033[0m origins finalized.")

        self.finalize_audits(glob_pattern="metrics_*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeMetricsExecutor(config, run_dir, dag_id, inputs_dict).execute()