# executors/exec_assemble_metrics.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_assemble_metrics import MetricsAssembleProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseRoutingExecutor
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class AssembleMetricsExecutor(BaseRoutingExecutor):
    """
    [GLOBAL-ARC-42], [GLOBAL-ARC-44] & [GLOBAL-ARC-31] Reduce Phase: Final Metrics Assembly (The Clean Slate).
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Analytics Reduce Phase (Assembly) under stage '{self.dag_id}'.")

        map_stage_dir = (
            self.inputs_dict["compute_metrics"]
            if "compute_metrics" in self.inputs_dict
            else next(iter(self.inputs_dict.values()), None)
        )
        if not map_stage_dir or not (map_stage_dir / "chunks").exists():
            logger.error("[GLOBAL-ARC-27] Map phase chunks directory missing from upstream dependency.")
            raise FileNotFoundError("Chunks directory from compute_metrics is missing.")

        context_id = f"exec_reduce_metrics_{self.dag_id}"
        conn = get_duckdb_connection(self.config, context_id=context_id)
        processor = MetricsAssembleProcessor(conn)

        try:
            contract = ParquetContractValidator._get_contract("exec_assemble_metrics")

            for _, costing, contour, task_label in self.iter_routing_profiles(sep="_"):
                chunks_profile_dir = map_stage_dir / "chunks" / task_label
                logger.info(f"Assembling Accessibility Metrics (Reduce Phase) for {task_label}...")

                out_table = f"out_metrics_{task_label.replace('-', '_')}"
                out_parquet = self.out_dir / self.metrics_filename(costing, contour)

                processor.process_reduce(chunks_dir=chunks_profile_dir, output_table_name=out_table)

                count = self.export_and_validate(
                    conn=conn,
                    table_name=out_table,
                    out_parquet=out_parquet,
                    contract=contract,
                    rule_tag="[GLOBAL-ARC-36]",
                    require_misc=False,
                    strict_row_group=True
                )

                logger.info(f"Successfully assembled metrics for {task_label} -> \033[1;92m{count}\033[0m origins finalized.")

            self.finalize_audits(glob_pattern="metrics_*.parquet", audit_fn=trigger_continuous_audits)

        except Exception as e:
            logger.error(f"Critical execution error in Metrics Reduce Phase: {e}")
            raise e
        finally:
            conn.close()


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    AssembleMetricsExecutor(config, run_dir, dag_id, inputs_dict).execute()