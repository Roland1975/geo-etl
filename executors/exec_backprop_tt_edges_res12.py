# executors/exec_backprop_tt_edges_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BackpropTtEdgesRes12Executor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 37: Vectorized Analytical Backpropagation res11/res9 -> res12 & Transit Synthesis.
    """

    def _discover_backprop_inputs(
        self,
    ) -> Tuple[
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
        Optional[str],
    ]:
        """1. Discovers upstream Parquets from Stages 30..36."""
        def _resolve_pq(stage_key: str, filename: str) -> Optional[str]:
            stg_dir = self.inputs_dict[stage_key] if stage_key in self.inputs_dict else None
            pq_path = (
                (stg_dir / filename)
                if (stg_dir and (stg_dir / filename).exists())
                else self.find_upstream_file(filename)
            )
            return f"read_parquet('{pq_path.as_posix()}')" if pq_path else None

        origins_expr = _resolve_pq("prep_origins_res11", "origins_res11.parquet")
        origin_map_expr = _resolve_pq("prep_origins_res11", "origin_res12_to_res11_map.parquet")
        t0d_expr = _resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet")
        t1d_expr = _resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet")
        t2d_s1_expr = _resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet")
        t2d_sn_expr = _resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet")
        sparse_expr = _resolve_pq("route_valhalla_sparse_res11", "sparse_edges_res11.parquet")
        macro_expr = _resolve_pq("probe_regional_macro_routes", "macro_edges_res9.parquet")
        return (
            origins_expr,
            origin_map_expr,
            t0d_expr,
            t1d_expr,
            t2d_s1_expr,
            t2d_sn_expr,
            sparse_expr,
            macro_expr,
        )

    def execute(self) -> None:
        """1. Runs BackpropTtEdgesRes12Processor and exports/validates res12_tt_edges.parquet."""
        logger.info(f"Starting Executor: Backpropagate TT Edges Res 12 under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.routing_tuples_cfg_csv"]
            _ = self.config[f"{self.dag_id}.oneway_detour_factor"]
            _ = self.config[f"{self.dag_id}.offset_walk_speed_mps"]
            _ = self.config[f"{self.dag_id}.max_edge_tt_sec"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        (
            orig_r11,
            orig_map,
            t0d,
            t1d,
            t2d_s1,
            t2d_sn,
            sparse_e,
            macro_e,
        ) = self._discover_backprop_inputs()
        t_edges = "out_backprop_res12_tt_edges"
        pq_edges = self.out_dir / "res12_tt_edges.parquet"

        with self.managed_processor(BackpropTtEdgesRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_backprop_edges_res12(
                orig_r11,
                orig_map,
                t0d,
                t1d,
                t2d_s1,
                t2d_sn,
                sparse_e,
                macro_e,
                t_edges,
                reports_out_dir=self.out_dir,
            )
            c_edges = self.export_and_validate(
                conn,
                t_edges,
                pq_edges,
                ParquetContractValidator.get_tt_edges_res12_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="origin_res12, target_res12, mode",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully backpropagated TT Edges Res 12 -> \033[1;92m{c_edges}\033[0m res12_tt_edges "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BackpropTtEdgesRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
