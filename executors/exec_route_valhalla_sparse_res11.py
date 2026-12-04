# executors/exec_route_valhalla_sparse_res11.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class RouteValhallaSparseRes11Executor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 35: Sparse H3 Res 11 Dual-Valhalla Matrix Routing & d=0 Short-Circuit.
    """

    def _discover_sparse_routing_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers Stage 30 origins_res11 and Stages 31..34 target Parquets."""
        return (
            self._resolve_pq("prep_origins_res11", "origins_res11.parquet"),
            self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
        )

    def execute(self) -> None:
        """1. Runs RouteValhallaSparseRes11Processor and exports/validates sparse_edges_res11.parquet."""
        logger.info(f"Starting Executor: Route Valhalla Sparse Res 11 under stage '{self.dag_id}'.")
        self.require_config_keys(
            "routing_tuples_cfg_csv",
            "valhalla_api_urls",
            "post_valhalla_reject_warn_pct",
            "extreme_circuity_threshold",
            "circuity_min_euclid_soft_m",
            "circuity_min_euclid_auto_m",
            "use_valhalla_cache",
            "use_isochrones_prefilter",
            "isochrone_prefilter_ring_k",
            "isochrone_prefilter_tc_trigger_sec",
            "isochrone_prefilter_tc_max_contour_min",
            "valhalla_fetch_margin_cap",
            "h3_res6_wave_size",
        )

        orig_r11, t0d, t1d, t2d_s1, t2d_sn = self._discover_sparse_routing_inputs()
        t_sparse = "out_sparse_edges_res11"
        pq_sparse = self.out_dir / "sparse_edges_res11.parquet"

        with self.managed_processor(RouteValhallaSparseRes11Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_sparse_valhalla_res11(
                orig_r11,
                t0d,
                t1d,
                t2d_s1,
                t2d_sn,
                t_sparse,
                reports_out_dir=self.out_dir,
            )
            c_edges = self.export_and_validate(
                conn,
                t_sparse,
                pq_sparse,
                ParquetContractValidator.get_sparse_edges_res11_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="origin_res11, target_res11, mode",
                strict_row_group=True,
                presorted_chunks_dir=proc.presorted_chunks_dir,
            )
            logger.info(
                f"Successfully routed Sparse Res 11 -> \033[1;92m{c_edges}\033[0m sparse_edges_res11 "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    RouteValhallaSparseRes11Executor(config, run_dir, dag_id, inputs_dict).execute()
