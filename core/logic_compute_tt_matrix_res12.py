# core/logic_compute_tt_matrix_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.compute_tt_matrix_res12 import (
    TtMatrixTargetsPrepMixin,
    TtMatrixValhallaClientMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, load_valhalla_routing_profiles_csv, log_perf

logger = logging.getLogger(__name__)
_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")

__all__ = ["ComputeTtMatrixRes12Processor"]


class ComputeTtMatrixRes12Processor(
    TtMatrixValhallaClientMixin,
    TtMatrixTargetsPrepMixin,
    BaseProcessor,
):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Zero-HTTP 100% SQL Vectorized DaaS Centrality & Accessibility KPIs Processor (75 columns).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._present_target_cat_keys: Optional[Set[str]] = None
        self.presorted_chunks_dir: Optional[Path] = None

    def _create_empty_outputs(self, output_table_name: str) -> None:
        """1. Creates a 0-row SSOT-typed res12_tt_matrix table [GLOBAL-ARC-14]."""
        self.presorted_chunks_dir = None
        self.conn.execute(f"DROP VIEW IF EXISTS {output_table_name}; DROP TABLE IF EXISTS {output_table_name}")
        self.create_empty_contract_relation(
            output_table_name, ParquetContractValidator.get_tt_matrix_res12_contract(), is_view=False
        )

    def _build_tt_matrix_res12(
        self,
        magnet_index_expr: Optional[str],
        magnet_features_expr: Optional[str],
        hw_targets_expr: Optional[str],
        output_table_name: str,
        nuisances_expr: Optional[str] = None,
        origins_res11_expr: Optional[str] = None,
        origin_map_expr: Optional[str] = None,
        targets_0d_expr: Optional[str] = None,
        targets_1d_expr: Optional[str] = None,
        targets_2d_s1_expr: Optional[str] = None,
        targets_2d_sn_expr: Optional[str] = None,
        macro_edges_expr: Optional[str] = None,
        probes_expr: Optional[str] = None,
        tt_edges_expr: Optional[str] = None,
        pyramid_scores_expr: Optional[str] = None,
        elected_poles_expr: Optional[str] = None,
    ) -> int:
        """1. Executes 01_targets_and_parents.sql, 02_tt_matrix_and_edges.sql, and 03_tt_matrix_pivot.sql."""
        cfg_rows = self.get_wide_daas_kpis_cfg()
        self.load_cfg_csv_to_temp_table(
            "backprop_tt_edges_res12.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_38"
        )
        self.load_cfg_csv_to_temp_table(
            "build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_iso_38"
        )
        nuis_cfg = self.load_cfg_csv_to_temp_table(
            "enrich_gtfs_layer_res12.local_nuisances_cfg_csv", "tmp_cfg_local_nuisances_38"
        )
        self.load_cfg_csv_to_temp_table(
            "compute_tt_matrix_res12.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene_38"
        )
        contract_38 = ParquetContractValidator.get_tt_matrix_res12_contract()
        csv_types = {k: r["output_dtype"].strip().upper() for k, r in cfg_rows.items() if r["enabled"].strip().lower() == "true"}
        if csv_types != {k: v.strip().upper() for k, v in contract_38.items()}:
            raise ValueError("[REG-VAL-05] [GLOBAL-ARC-36] wide_daas_kpis_cfg.csv (kpi_col_name, output_dtype) diverges from res12_tt_matrix contract.")
        for kpi_col, r in cfg_rows.items():
            np_col = r["nuisance_or_perim_col"].strip()
            if np_col not in ("NONE", "euclid_dist_m") and np_col not in nuis_cfg:
                raise ValueError(f"[REG-VAL-05] [GLOBAL-ARC-25] Invalid nuisance_or_perim_col='{np_col}' for KPI '{kpi_col}'.")
        if not magnet_index_expr or not self.get_relation_columns(magnet_index_expr):
            return 0

        v = ParquetContractValidator(metric_crs=self.metric_crs)
        feat_s = self.ensure_relation_or_empty(
            magnet_features_expr, "tmp_empty_38_feat", v.get_contract("ov_super_magnet_features")
        )
        hw_s = self.ensure_relation_or_empty(
            hw_targets_expr, "tmp_empty_38_hw", v.get_contract("ov_highway_access_targets")
        )
        nuis_ctr = {**v.get_contract("ov_magnet_nuisances_res12"), "dist_rail_track_m": "DOUBLE", "dist_tram_track_m": "DOUBLE", "dist_bus_route_m": "DOUBLE"}
        nuis_s = self.ensure_relation_or_empty(nuisances_expr, "tmp_empty_38_nuis", nuis_ctr)
        orig_s = self.ensure_relation_or_empty(origins_res11_expr, "tmp_empty_38_orig", v.get_contract("ov_origins_res11"))
        omap_s = self.ensure_relation_or_empty(origin_map_expr, "tmp_empty_38_omap", v.get_contract("ov_origin_res12_to_res11_map"))
        t0d_s = self.ensure_relation_or_empty(
            targets_0d_expr, "tmp_empty_38_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract()
        )
        t1d_s = self.ensure_relation_or_empty(targets_1d_expr, "tmp_empty_38_t1d", v.get_contract("ov_targets_1d_line_res11"))
        t2d_s1 = self.ensure_relation_or_empty(targets_2d_s1_expr, "tmp_empty_38_t2d_s1", v.get_contract("ov_targets_2d_single_street"))
        t2d_sn = self.ensure_relation_or_empty(targets_2d_sn_expr, "tmp_empty_38_t2d_sn", v.get_contract("ov_targets_2d_multi_street"))
        mac_s = self.ensure_relation_or_empty(
            macro_edges_expr, "tmp_empty_38_macro", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
        )
        prb_s = self.ensure_relation_or_empty(
            probes_expr, "tmp_empty_38_probes", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()
        )
        edges_s = self.ensure_relation_or_empty(
            tt_edges_expr, "tmp_empty_38_edges", ParquetContractValidator.get_tt_edges_res12_contract()
        )
        pscores_s = self.ensure_relation_or_empty(
            pyramid_scores_expr, "tmp_empty_38_pscores", ParquetContractValidator.get_magnet_pyramid_scores_res12_contract()
        )
        epoles_s = self.ensure_relation_or_empty(
            elected_poles_expr, "tmp_empty_38_epoles", ParquetContractValidator.get_elected_nms_poles_res11_contract()
        )

        s1 = (_TT_SQL_DIR / "01_targets_and_parents.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnet_index_expr=magnet_index_expr,
                nuisances_expr=nuis_s,
                origins_res11_expr=orig_s,
                origin_map_expr=omap_s,
                targets_0d_expr=t0d_s,
                targets_1d_expr=t1d_s,
                targets_2d_s1_expr=t2d_s1,
                targets_2d_sn_expr=t2d_sn,
                magnet_features_expr=feat_s,
                hw_targets_expr=hw_s,
                pyramid_scores_expr=pscores_s,
                elected_poles_expr=epoles_s,
                fb_mw=float(cfg_rows["dist_motorway_track_m"]["floor_or_cap_val"]),
                fb_pr=float(cfg_rows["dist_primary_track_m"]["floor_or_cap_val"]),
                fb_rl=float(cfg_rows["dist_rail_track_m"]["floor_or_cap_val"]),
                fb_tr=float(cfg_rows["dist_tram_track_m"]["floor_or_cap_val"]),
                fb_pk=float(nuis_cfg["dist_park_perim_m"]["fallback_max_dist_m"]),
                fb_cp=float(nuis_cfg["dist_campus_perim_m"]["fallback_max_dist_m"]),
            )
        )
        self._present_target_cat_keys = {
            str(r[0]) for r in self.conn.execute("SELECT DISTINCT cat_key FROM tmp_tt_entity_targets WHERE cat_key IS NOT NULL").fetchall()
        }
        n_mag = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_road_magnets").fetchone()
        if not n_mag or int(n_mag[0]) == 0:
            return 0

        if "gravity_food_walk" not in cfg_rows:
            raise KeyError("[GLOBAL-ARC-25] KPI 'gravity_food_walk' missing from wide_daas_kpis_cfg.csv")
        max_food_tt_s = int(float(cfg_rows["gravity_food_walk"]["max_tt_filter_s"]))
        cfg_max_edge = int(self.config["compute_tt_matrix_res12.max_edge_tt_sec"])
        routable_profs = [p for p in load_valhalla_routing_profiles_csv(self.config) if p["is_matrix_routable"]]
        max_edge_sec = max([cfg_max_edge] + [int(c) * 60 for p in routable_profs for c in p["contours"]])
        max_stored_tt = int(self.config["global.valhalla_max_stored_tt_sec"])
        barrier_floors = {
            float(cfg_rows[k]["floor_or_cap_val"])
            for k in ("barrier_ratio_park_walk", "barrier_ratio_campus_walk", "barrier_ratio_n1_retail_walk", "barrier_ratio_n2_quarter_walk")
        }
        if len(barrier_floors) != 1 or next(iter(barrier_floors)) <= 0.0:
            raise ValueError(f"[REG-VAL-05] [GLOBAL-ARC-25] Inconsistent or non-positive barrier floor_or_cap_val in wide_daas_kpis_cfg.csv: {sorted(barrier_floors)}")
        barrier_floor_m = next(iter(barrier_floors))
        circ_min_euclid_m = float(cfg_rows["circuity_walk"]["param_1"])
        circ_max_euclid_m = float(cfg_rows["circuity_walk"]["param_2"])
        circ_max_cap = float(cfg_rows["circuity_walk"]["floor_or_cap_val"])
        hansen_beta = float(cfg_rows["gravity_food_walk"]["param_1"])

        self.presorted_chunks_dir = None
        try:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_tt_macro_edges_scoped AS SELECT me.parent_res9::BIGINT AS parent_res9, "
                f"me.target_res11::BIGINT AS target_res11, me.mode::VARCHAR AS mode, me.travel_time_sec::SMALLINT AS travel_time_sec, "
                f"me.network_dist_m::INTEGER AS network_dist_m FROM {mac_s} me "
                f"SEMI JOIN (SELECT DISTINCT h3_res9 FROM tmp_tt_road_magnets) rm ON me.parent_res9 = rm.h3_res9 "
                f"WHERE me.travel_time_sec >= 0 ORDER BY me.parent_res9 ASC; "
                f"CREATE OR REPLACE TEMP TABLE tmp_tt_active_r12 AS SELECT DISTINCT h3_res12::BIGINT AS h3_res12 FROM {omap_s} "
                f"WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 ORDER BY 1 ASC; "
                f"CREATE OR REPLACE TEMP TABLE tmp_tt_probes_dedup AS SELECT parent_res9, MIN(tc_vs_car_ratio)::DOUBLE AS tc_vs_car_ratio FROM {prb_s} GROUP BY 1"
            )
            s2_base = self.render_sql(
                (_TT_SQL_DIR / "02_tt_matrix_and_edges.sql").read_text(encoding="utf-8"),
                tt_edges_expr=edges_s,
                macro_edges_expr="tmp_tt_macro_edges_scoped",
                origin_map_expr="tmp_tt_active_r12",
                max_edge_tt_sec=max_edge_sec,
                max_stored_tt_sec=max_stored_tt,
                offset_walk_mps=float(self.config["compute_tt_matrix_res12.offset_walk_speed_mps"]),
                offset_bike_mps=float(self.config["compute_tt_matrix_res12.offset_bike_speed_mps"]),
                offset_auto_mps=float(self.config["compute_tt_matrix_res12.offset_auto_speed_mps"]),
                transit_wait_penalty_sec=int(self.config["compute_tt_matrix_res12.transit_wait_penalty_sec"]),
                transit_tram_rail_speed_mps=float(self.config["compute_tt_matrix_res12.transit_tram_rail_speed_mps"]),
                transit_bus_speed_mps=float(self.config["compute_tt_matrix_res12.transit_bus_speed_mps"]),
                circ_min_net_m=int(self.config["compute_tt_matrix_res12.circuity_min_net_dist_m"]),
                circ_min_euclid_m=circ_min_euclid_m,
                circ_max_euclid_m=circ_max_euclid_m,
                circ_max_cap=circ_max_cap,
                default_circ_walk=float(self.config["compute_tt_matrix_res12.default_circuity_walk"]),
                hansen_beta=hansen_beta,
                max_food_tt_s=max_food_tt_s,
            )
            s3_rendered = self.render_sql(
                (_TT_SQL_DIR / "03_tt_matrix_pivot.sql").read_text(encoding="utf-8"),
                output_table_name=output_table_name,
                probes_expr="tmp_tt_probes_dedup",
                origin_map_expr="tmp_tt_active_r12",
                barrier_floor_m=barrier_floor_m,
                default_circ_walk=float(self.config["compute_tt_matrix_res12.default_circuity_walk"]),
                fl_quiet_mw=float(cfg_rows["quiet_motorway_access_ratio"]["floor_or_cap_val"]),
                fl_quiet_pr=float(cfg_rows["quiet_primary_access_ratio"]["floor_or_cap_val"]),
                fl_quiet_tr=float(cfg_rows["quiet_tram_access_ratio"]["floor_or_cap_val"]),
                fl_disp=float(cfg_rows["disp_ratio_hospital_auto"]["floor_or_cap_val"]),
                fl_modal=float(cfg_rows["modal_tc_vs_auto_n3_urban_core"]["floor_or_cap_val"]),
                fl_tc_car=float(cfg_rows["tc_vs_car_ratio"]["floor_or_cap_val"]),
                fb_mw_au1=float(cfg_rows["quiet_motorway_access_ratio"]["fallback_den_s"]),
                fb_pr_au1=float(cfg_rows["quiet_primary_access_ratio"]["fallback_den_s"]),
                fb_tr_tt1=float(cfg_rows["quiet_tram_access_ratio"]["fallback_den_s"]),
                fb_disp_num=float(cfg_rows["disp_ratio_hospital_auto"]["fallback_num_s"]),
                fb_modal_num=float(cfg_rows["modal_tc_vs_auto_n3_urban_core"]["fallback_num_s"]),
                fb_modal_den=float(cfg_rows["modal_tc_vs_auto_n3_urban_core"]["fallback_den_s"]),
            )
            n_rows = self._run_windowed_tt_matrix_pivot(s2_base, s3_rendered, output_table_name)
        finally:
            self.conn.execute("DROP TABLE IF EXISTS tmp_tt_macro_edges_scoped; DROP TABLE IF EXISTS tmp_tt_active_r12; DROP TABLE IF EXISTS tmp_tt_probes_dedup")
        if n_rows > 0 and self.presorted_chunks_dir is not None:
            self.conn.execute(f"DROP VIEW IF EXISTS {output_table_name}; DROP TABLE IF EXISTS {output_table_name}")
            self.create_chunks_view(output_table_name, self.presorted_chunks_dir)
        return n_rows

    def process_tt_matrix(
        self,
        magnet_index_expr: Optional[str],
        magnet_features_expr: Optional[str],
        hw_targets_expr: Optional[str],
        output_table_name: str,
        nuisances_expr: Optional[str] = None,
        origins_res11_expr: Optional[str] = None,
        origin_map_expr: Optional[str] = None,
        targets_0d_expr: Optional[str] = None,
        targets_1d_expr: Optional[str] = None,
        targets_2d_s1_expr: Optional[str] = None,
        targets_2d_sn_expr: Optional[str] = None,
        macro_edges_expr: Optional[str] = None,
        probes_expr: Optional[str] = None,
        tt_edges_expr: Optional[str] = None,
        reports_out_dir: Optional[Path] = None,
        pyramid_scores_expr: Optional[str] = None,
        elected_poles_expr: Optional[str] = None,
    ) -> List[Path]:
        """1. Executes zero-HTTP SQL KPI pivot for res12_tt_matrix and emits ASCII audit report."""
        t0 = time.time()
        with heartbeat_monitor("38.1 Zero-HTTP SQL Pivot of 75 DaaS Centrality KPIs", "compute_tt_matrix_res12"):
            if self._build_tt_matrix_res12(
                magnet_index_expr=magnet_index_expr,
                magnet_features_expr=magnet_features_expr,
                hw_targets_expr=hw_targets_expr,
                output_table_name=output_table_name,
                nuisances_expr=nuisances_expr,
                origins_res11_expr=origins_res11_expr,
                origin_map_expr=origin_map_expr,
                targets_0d_expr=targets_0d_expr,
                targets_1d_expr=targets_1d_expr,
                targets_2d_s1_expr=targets_2d_s1_expr,
                targets_2d_sn_expr=targets_2d_sn_expr,
                macro_edges_expr=macro_edges_expr,
                probes_expr=probes_expr,
                tt_edges_expr=tt_edges_expr,
                pyramid_scores_expr=pyramid_scores_expr,
                elected_poles_expr=elected_poles_expr,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in compute_tt_matrix_res12.")
                self._create_empty_outputs(output_table_name)
                return []
        log_perf("38.1 Zero-HTTP SQL Pivot of 75 DaaS Centrality KPIs", t0, "compute_tt_matrix_res12", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["compute_tt_matrix_res12.export_ascii_reports"]):
            _, rep_txt = self.generate_tt_matrix_kpis_audit_report(reports_out_dir, output_table_name)
            return [rep_txt]
        return []
