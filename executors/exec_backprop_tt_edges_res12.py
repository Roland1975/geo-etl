# executors/exec_backprop_tt_edges_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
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
        return (
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
            self._resolve_pq("prep_origins_res11", "origin_res12_to_res11_map.parquet"),
            self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
            self._resolve_pq("route_valhalla_sparse_res11", "sparse_edges_res11.parquet"),
            self._resolve_pq("probe_regional_macro_routes", "macro_edges_res9.parquet"),
        )

    def execute(self) -> None:
        """1. Runs BackpropTtEdgesRes12Processor and exports/validates res12_tt_edges.parquet."""
        logger.info(f"Starting Executor: Backpropagate TT Edges Res 12 under stage '{self.dag_id}'.")
        self.require_config_keys(
            "routing_tuples_cfg_csv",
            "gtfs_route_types_cfg_csv",
            "oneway_detour_factor",
            "offset_walk_speed_mps",
            "offset_bike_speed_mps",
            "offset_auto_speed_mps",
            "transit_wait_penalty_sec",
            "transit_tram_rail_speed_mps",
            "transit_bus_speed_mps",
            "max_edge_tt_sec",
            "enable_transit_synthesis",
        )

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
                presorted_chunks_dir=proc.presorted_chunks_dir,
            )
            logger.info(
                f"Successfully backpropagated TT Edges Res 12 -> \033[1;92m{c_edges}\033[0m res12_tt_edges "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BackpropTtEdgesRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
