# executors/exec_compute_tt_matrix_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import resolve_infra_v3_table_expr, resolve_overture_v3_routing_path
from core.utils.utils_execution import trigger_continuous_audits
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
        """1. Resolves upstream GeoParquets (run-first, direct INFRA v3 pillars & OVERTURE v3 derived/routing/ fallback)."""
        idx_expr = self._resolve_pq("build_daas_index_res12", "super_magnet_index.parquet")
        feat_expr = self._resolve_pq("snap_facade_entities_res12", "super_magnet_features.parquet")
        hw_expr = self._resolve_pq("build_road_magnets_res12", "highway_access_targets.parquet")
        nuis_expr = self._resolve_pq("compute_local_nuisances_res12", "magnet_nuisances_res12.parquet")
        orig_expr = self._resolve_pq("prep_origins_res11", "origins_res11.parquet")
        omap_expr = self._resolve_pq("prep_origins_res11", "origin_res12_to_res11_map.parquet")
        t0d_expr = self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet")
        t1d_expr = self._resolve_pq("prep_targets_1d_line", "targets_1d_line_res11.parquet")
        t2d_s1_expr = self._resolve_pq("prep_targets_2d_single_street", "targets_2d_single_street.parquet")
        t2d_sn_expr = self._resolve_pq("prep_targets_2d_multi_street", "targets_2d_multi_street.parquet")
        mac_expr = self._resolve_pq("probe_regional_macro_routes", "macro_edges_res9.parquet")
        prb_expr = self._resolve_pq("probe_regional_macro_routes", "transit_hub_probes_res9.parquet")
        edges_expr = self._resolve_pq("backprop_tt_edges_res12", "res12_tt_edges.parquet")
        pscores_expr = self._resolve_pq("build_pyramid_poles_nms", "magnet_pyramid_scores_res12.parquet")
        epoles_expr = self._resolve_pq("build_pyramid_poles_nms", "elected_nms_poles_res11.parquet")

        if mac_expr is None:
            mac_expr, mc_parts = resolve_infra_v3_table_expr(self.config, "macro_edges_res9_cache")
            if mac_expr is not None:
                logger.info(f"[REG-VAL-05] Stage 38 direct INFRA v3 read: macro_edges_res9_cache ({len(mc_parts)} H3 Res 6 partitions, hive_partitioning=false).")
        if prb_expr is None:
            prb_expr, prb_parts = resolve_infra_v3_table_expr(self.config, "transit_probes_res9_cache")
            if prb_expr is not None:
                logger.info(f"[REG-VAL-05] Stage 38 direct INFRA v3 read: transit_probes_res9_cache ({len(prb_parts)} H3 Res 6 partitions, hive_partitioning=false).")

        if orig_expr is None and omap_expr is None:
            ov_orig = resolve_overture_v3_routing_path(self.config, "ov_origins_res11.parquet")
            ov_omap = resolve_overture_v3_routing_path(self.config, "ov_origin_res12_to_res11_map.parquet")
            if ov_orig is not None and ov_omap is not None:
                orig_expr = f"read_parquet('{ov_orig.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                omap_expr = f"read_parquet('{ov_omap.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t0d_expr is None:
                    t0d_paths: List[Path] = []
                    ov_t0d = resolve_overture_v3_routing_path(self.config, "targets_0d_overture_res11.parquet")
                    if ov_t0d is not None:
                        t0d_paths.append(ov_t0d)
                    _, tr_t0d_paths = resolve_infra_v3_table_expr(self.config, "targets_0d_transit_res11")
                    t0d_paths.extend(tr_t0d_paths)
                    if t0d_paths:
                        pq_list = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in t0d_paths)
                        t0d_expr = f"read_parquet([{pq_list}], hive_partitioning=false)"
                if t1d_expr is None:
                    p1d = resolve_overture_v3_routing_path(self.config, "ov_targets_1d_line_res11.parquet")
                    if p1d is not None:
                        t1d_expr = f"read_parquet('{p1d.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t2d_s1_expr is None:
                    ps1 = resolve_overture_v3_routing_path(self.config, "ov_targets_2d_single_street.parquet")
                    if ps1 is not None:
                        t2d_s1_expr = f"read_parquet('{ps1.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if t2d_sn_expr is None:
                    psn = resolve_overture_v3_routing_path(self.config, "ov_targets_2d_multi_street.parquet")
                    if psn is not None:
                        t2d_sn_expr = f"read_parquet('{psn.as_posix().replace(chr(39), chr(39)*2)}', hive_partitioning=false)"
                if epoles_expr is None:
                    ep_paths: List[Path] = []
                    ov_ep = resolve_overture_v3_routing_path(self.config, "ov_elected_nms_poles_res11.parquet")
                    if ov_ep is not None:
                        ep_paths.append(ov_ep)
                    _, inf_ep_paths = resolve_infra_v3_table_expr(self.config, "elected_nms_poles_infra_res11")
                    ep_paths.extend(inf_ep_paths)
                    if ep_paths:
                        pq_list = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in ep_paths)
                        epoles_expr = f"read_parquet([{pq_list}], hive_partitioning=false)"
                logger.info("[REG-VAL-05] Stage 38 direct OVERTURE v3 derived/routing/ inputs mounted.")
        return (
            idx_expr, feat_expr, hw_expr, nuis_expr, orig_expr, omap_expr,
            t0d_expr, t1d_expr, t2d_s1_expr, t2d_sn_expr, mac_expr, prb_expr, edges_expr,
            pscores_expr, epoles_expr,
        )

    def execute(self) -> None:
        """1. Executes ComputeTtMatrixRes12Processor and exports/validates res12_tt_matrix.parquet."""
        logger.info(f"Starting Executor: Zero-HTTP H3 Res 12 Centrality KPIs Matrix under stage '{self.dag_id}'.")
        self.require_config_keys(
            "wide_daas_kpis_cfg_csv",
            "targets_0d_hygiene_cfg_csv",
            "offset_walk_speed_mps",
            "offset_bike_speed_mps",
            "offset_auto_speed_mps",
            "max_edge_tt_sec",
            "transit_wait_penalty_sec",
            "transit_tram_rail_speed_mps",
            "transit_bus_speed_mps",
        )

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
                reports_out_dir=None,
                pyramid_scores_expr=pscores_expr,
                elected_poles_expr=epoles_expr,
            )
            count_mat = self.export_and_validate(
                conn=conn, table_name=out_table, out_parquet=out_parquet, contract=mat_contract,
                rule_tag="[REG-VAL-05]", require_misc=False, order_by="h3_res12", strict_row_group=True,
                presorted_chunks_dir=proc.presorted_chunks_dir,
            )
            if count_mat > 0 and bool(self.config["compute_tt_matrix_res12.export_ascii_reports"]):
                audit_src = f"read_parquet('{out_parquet.as_posix()}')" if out_parquet.is_file() else out_table
                proc.generate_tt_matrix_kpis_audit_report(self.out_dir, audit_src)
            logger.info(
                f"Successfully computed H3 Res 12 Centrality KPIs Matrix -> \033[1;92m{count_mat}\033[0m magnets "
                f"({out_parquet.name}, 75 cols)."
            )
        self.finalize_audits(glob_pattern="res12_tt_matrix.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    ComputeTtMatrixRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
