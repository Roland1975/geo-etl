# executors/exec_compute_tt_matrix_res12.py
# VERSION ID: 06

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
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 38: Zero-HTTP H3 Res 12 DaaS Centrality & Accessibility KPIs Matrix Executor (75 columns).
    """

    def _discover_tt_inputs(
        self,
    ) -> Tuple[
        Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str]
    ]:
        """1. Resolves upstream GeoParquets from Stages 18, 19, 20, 21, 25, 30..34, 36, and 37."""
        def _pq(fname: str) -> Optional[str]:
            p = self.find_upstream_file(fname)
            return f"read_parquet('{p.as_posix()}')" if p else None

        return (
            _pq("super_magnet_index.parquet"),
            _pq("super_magnet_features.parquet"),
            _pq("highway_access_targets.parquet"),
            _pq("magnet_nuisances_res12.parquet"),
            _pq("origins_res11.parquet"),
            _pq("origin_res12_to_res11_map.parquet"),
            _pq("targets_0d_point_res11.parquet"),
            _pq("targets_1d_line_res11.parquet"),
            _pq("targets_2d_single_street.parquet"),
            _pq("targets_2d_multi_street.parquet"),
            _pq("macro_edges_res9.parquet"),
            _pq("transit_hub_probes_res9.parquet"),
            _pq("res12_tt_edges.parquet"),
            _pq("magnet_pyramid_scores_res12.parquet"),
            _pq("elected_nms_poles_res11.parquet"),
        )

    def execute(self) -> None:
        """1. Executes ComputeTtMatrixRes12Processor and exports/validates res12_tt_matrix.parquet."""
        logger.info(f"Starting Executor: Zero-HTTP H3 Res 12 Centrality KPIs Matrix under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.wide_daas_kpis_cfg_csv"]
            _ = self.config[f"{self.dag_id}.hansen_gravity_beta"]
            _ = self.config[f"{self.dag_id}.transit_wait_penalty_sec"]
            _ = self.config[f"{self.dag_id}.transit_tram_rail_speed_mps"]
            _ = self.config[f"{self.dag_id}.transit_bus_speed_mps"]
            _ = self.config[f"{self.dag_id}.barrier_floor_m"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        (
            idx_expr, feat_expr, hw_expr, nuis_expr, orig_expr, omap_expr,
            t0d_expr, t1d_expr, t2d_s1_expr, t2d_sn_expr, mac_expr, prb_expr, edges_expr,
            pscores_expr, epoles_expr,
        ) = self._discover_tt_inputs()
        mat_contract = ParquetContractValidator.get_tt_matrix_res12_contract()
        out_table = "out_res12_tt_matrix"
        out_parquet = self.out_dir / "res12_tt_matrix.parquet"

        with self.managed_processor(ComputeTtMatrixRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            proc.process_tt_matrix(
                magnet_index_expr=idx_expr,
                magnet_features_expr=feat_expr,
                hw_targets_expr=hw_expr,
                output_table_name=out_table,
                nuisances_expr=nuis_expr,
                origins_res11_expr=orig_expr,
                origin_map_expr=omap_expr,
                targets_0d_expr=t0d_expr,
                targets_1d_expr=t1d_expr,
                targets_2d_s1_expr=t2d_s1_expr,
                targets_2d_sn_expr=t2d_sn_expr,
                macro_edges_expr=mac_expr,
                probes_expr=prb_expr,
                tt_edges_expr=edges_expr,
                reports_out_dir=self.out_dir,
                pyramid_scores_expr=pscores_expr,
                elected_poles_expr=epoles_expr,
            )
            count_mat = self.export_and_validate(
                conn=conn, table_name=out_table, out_parquet=out_parquet, contract=mat_contract,
                rule_tag="[REG-VAL-05]", require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully computed H3 Res 12 Centrality KPIs Matrix -> \033[1;92m{count_mat}\033[0m magnets "
                f"({out_parquet.name}, 75 cols). | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="res12_tt_matrix.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeTtMatrixRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
