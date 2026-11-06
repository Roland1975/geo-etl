# executors/exec_compute_tt_matrix_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class ComputeTtMatrixRes12Executor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 35: Hierarchical H3 Res 12 Valhalla Travel-Time Matrix Executor.
    """

    def _discover_tt_inputs(self) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
        """1. Resolves super_magnet_index, super_magnet_features, highway_access_targets, and routing_origins_res9."""
        idx_pq = self.find_upstream_file("super_magnet_index.parquet")
        feat_pq = self.find_upstream_file("super_magnet_features.parquet")
        hw_pq = self.find_upstream_file("highway_access_targets.parquet")
        o9_pq = self.find_upstream_file("routing_origins_res9.parquet")
        return (
            f"read_parquet('{idx_pq.as_posix()}')" if idx_pq else None,
            f"read_parquet('{feat_pq.as_posix()}')" if feat_pq else None,
            f"read_parquet('{hw_pq.as_posix()}')" if hw_pq else None,
            f"read_parquet('{o9_pq.as_posix()}')" if o9_pq else None,
        )

    def execute(self) -> None:
        """1. Executes ComputeTtMatrixRes12Processor and exports/validates res12_tt_matrix.parquet."""
        logger.info(f"Starting Executor: Hierarchical H3 Res 12 Travel-Time Matrix under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.valhalla_api_url"]
            _ = self.config[f"{self.dag_id}.local_ring_k"]
            _ = self.config[f"{self.dag_id}.hansen_gravity_beta"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        idx_expr, feat_expr, hw_expr, o9_expr = self._discover_tt_inputs()
        contract = ParquetContractValidator.get_tt_matrix_res12_contract()
        out_table = "out_res12_tt_matrix"
        out_parquet = self.out_dir / "res12_tt_matrix.parquet"

        with self.managed_processor(ComputeTtMatrixRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            proc.process_tt_matrix(
                magnet_index_expr=idx_expr,
                magnet_features_expr=feat_expr,
                hw_targets_expr=hw_expr,
                orig_res9_expr=o9_expr,
                output_table_name=out_table,
            )
            count = self.export_and_validate(
                conn=conn, table_name=out_table, out_parquet=out_parquet, contract=contract,
                rule_tag="[REG-VAL-05]", require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully computed H3 Res 12 Travel-Time Matrix -> \033[1;92m{count}\033[0m magnets saved "
                f"({out_parquet.name}). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="res12_tt_matrix*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeTtMatrixRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
