# executors/exec_compute_tt_matrix_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_stage_paths import resolve_overture_v3_routing_path
from core.utils.dag.infra_pillars_guard import resolve_infra_v3_table_expr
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
        """1. Resolves upstream GeoParquets (run stages, direct INFRA v3 pillars & OVERTURE v3 derived/{morphology,routing}/)."""
        idx_expr = self._resolve_pq("build_daas_index_res12", "super_magnet_index.parquet")
        gtfs_feat = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_features.parquet")
        gtfs_nuis = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_nuisances_res12.parquet")
        feat_expr = self.resolve_overture_v3_expr(
            "ov_super_magnet_features.parquet", subdir="morphology", scope="halo", extra_expr=gtfs_feat
        )
        hw_expr = self.resolve_overture_v3_expr("ov_highway_access_targets.parquet", subdir="morphology")
        ov_nuis = self.resolve_overture_v3_expr("ov_magnet_nuisances_res12.parquet", subdir="morphology", scope="toi")
        if ov_nuis and gtfs_nuis:
            nuis_expr: Optional[str] = (
                f"(SELECT o.magnet_id, o.h3_res12, o.h3_res9, o.h3_res8, o.dist_motorway_track_m, o.dist_primary_track_m, "
                f"g.dist_rail_track_m, g.dist_tram_track_m, g.dist_bus_route_m, o.dist_industrial_m, o.dist_nightlife_m, "
                f"o.dist_park_perim_m, o.dist_campus_perim_m, o.dist_aerodrome_perim_m "
                f"FROM {ov_nuis} o LEFT JOIN {gtfs_nuis} g ON o.h3_res12 = g.h3_res12)"
            )
        elif ov_nuis:
            nuis_expr = (
                f"(SELECT o.magnet_id, o.h3_res12, o.h3_res9, o.h3_res8, o.dist_motorway_track_m, o.dist_primary_track_m, "
                f"NULL::DOUBLE AS dist_rail_track_m, NULL::DOUBLE AS dist_tram_track_m, NULL::DOUBLE AS dist_bus_route_m, "
                f"o.dist_industrial_m, o.dist_nightlife_m, o.dist_park_perim_m, o.dist_campus_perim_m, o.dist_aerodrome_perim_m FROM {ov_nuis} o)"
            )
        else:
            nuis_expr = None
        t0d_expr = self._resolve_pq("prep_targets_0d_point", "targets_0d_point_res11.parquet")
        edges_expr = self._resolve_pq("backprop_tt_edges_res12", "res12_tt_edges.parquet")
        pscores_expr = self._resolve_pq("build_pyramid_poles_nms", "magnet_pyramid_scores_res12.parquet")
        epoles_expr = self._resolve_pq("build_pyramid_poles_nms", "elected_nms_poles_res11.parquet")
        orig_expr = self.resolve_overture_v3_expr("ov_origins_res11.parquet", subdir="routing", scope="toi")
        omap_expr = self.resolve_overture_v3_expr("ov_origin_res12_to_res11_map.parquet", subdir="routing", scope="toi")
        t1d_expr = self.resolve_overture_v3_expr("ov_targets_1d_line_res11.parquet", subdir="routing")
        t2d_s1_expr = self.resolve_overture_v3_expr("ov_targets_2d_single_street.parquet", subdir="routing")
        t2d_sn_expr = self.resolve_overture_v3_expr("ov_targets_2d_multi_street.parquet", subdir="routing")

        mac_expr, mc_parts = resolve_infra_v3_table_expr(self.config, "macro_edges_res9_cache")
        if mac_expr is not None:
            logger.info(f"[REG-VAL-05] Stage 38 direct INFRA v3 read: macro_edges_res9_cache ({len(mc_parts)} H3 Res 6 partitions, hive_partitioning=false).")
        prb_expr, prb_parts = resolve_infra_v3_table_expr(self.config, "transit_probes_res9_cache")
        if prb_expr is not None:
            logger.info(f"[REG-VAL-05] Stage 38 direct INFRA v3 read: transit_probes_res9_cache ({len(prb_parts)} H3 Res 6 partitions, hive_partitioning=false).")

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
        if orig_expr is not None and omap_expr is not None:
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
