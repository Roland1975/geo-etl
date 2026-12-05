# executors/exec_backprop_tt_edges_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import resolve_infra_v3_table_expr, resolve_overture_v3_routing_path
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
        Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Optional[str],
    ]:
        """1. Discovers upstream Parquets (run-first, direct INFRA v3 pillars & OVERTURE v3 derived/routing/ fallback)."""
        orig_r11 = self._resolve_pq("prep_origins_res11", "origins_res11.parquet")
        orig_map = self._resolve_pq("prep_origins_res11", "origin_res12_to_res11_map.parquet")
        t0d = self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet")
        t1d = self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet")
        t2d_s1 = self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet")
        t2d_sn = self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet")
        sparse_e = self._resolve_pq("route_valhalla_sparse_res11", "sparse_edges_res11.parquet")
        macro_e = self._resolve_pq("probe_regional_macro_routes", "macro_edges_res9.parquet")

        if sparse_e is None:
            sparse_e, sp_parts = resolve_infra_v3_table_expr(self.config, "edges_res11_cache")
            if sparse_e is not None:
                logger.info(f"[REG-VAL-05] Stage 37 direct INFRA v3 read: edges_res11_cache ({len(sp_parts)} H3 Res 6 partitions, hive_partitioning=false).")
        if macro_e is None:
            macro_e, mc_parts = resolve_infra_v3_table_expr(self.config, "macro_edges_res9_cache")
            if macro_e is not None:
                logger.info(f"[REG-VAL-05] Stage 37 direct INFRA v3 read: macro_edges_res9_cache ({len(mc_parts)} H3 Res 6 partitions, hive_partitioning=false).")

        if orig_r11 is None and orig_map is None:
            ov_orig = resolve_overture_v3_routing_path(self.config, "ov_origins_res11.parquet")
            ov_omap = resolve_overture_v3_routing_path(self.config, "ov_origin_res12_to_res11_map.parquet")
            if ov_orig is not None and ov_omap is not None:
                orig_r11 = f"read_parquet('{ov_orig.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                orig_map = f"read_parquet('{ov_omap.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t0d is None:
                    t0d_paths: List[Path] = []
                    ov_t0d = resolve_overture_v3_routing_path(self.config, "targets_0d_overture_res11.parquet")
                    if ov_t0d is not None:
                        t0d_paths.append(ov_t0d)
                    _, tr_t0d_paths = resolve_infra_v3_table_expr(self.config, "targets_0d_transit_res11")
                    t0d_paths.extend(tr_t0d_paths)
                    if t0d_paths:
                        pq_list = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in t0d_paths)
                        t0d = f"read_parquet([{pq_list}], hive_partitioning=false)"
                if t1d is None:
                    p1d = resolve_overture_v3_routing_path(self.config, "ov_targets_1d_line_res11.parquet")
                    if p1d is not None:
                        t1d = f"read_parquet('{p1d.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t2d_s1 is None:
                    ps1 = resolve_overture_v3_routing_path(self.config, "ov_targets_2d_single_street.parquet")
                    if ps1 is not None:
                        t2d_s1 = f"read_parquet('{ps1.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t2d_sn is None:
                    psn = resolve_overture_v3_routing_path(self.config, "ov_targets_2d_multi_street.parquet")
                    if psn is not None:
                        t2d_sn = f"read_parquet('{psn.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                logger.info("[REG-VAL-05] Stage 37 direct OVERTURE v3 derived/routing/ inputs mounted.")
        return (orig_r11, orig_map, t0d, t1d, t2d_s1, t2d_sn, sparse_e, macro_e)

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
