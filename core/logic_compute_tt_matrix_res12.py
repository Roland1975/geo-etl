# core/logic_compute_tt_matrix_res12.py
# VERSION ID: 10

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.compute_tt_matrix_res12 import (
    TtMatrixTargetsPrepMixin,
    TtMatrixValhallaClientMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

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
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Zero-HTTP 100% SQL Vectorized DaaS Centrality & Accessibility KPIs Processor (75 columns).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._wide_daas_kpis_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None

    def _create_empty_outputs(self, output_table_name: str) -> None:
        """1. Creates a 0-row SSOT-typed res12_tt_matrix table [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {output_table_name}")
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
        rt_key = "route_valhalla_sparse_res11.routing_tuples_cfg_csv"
        if rt_key not in self.config:
            self.config[rt_key] = "config/csv/routing_tuples_cfg.csv"
        self.load_cfg_csv_to_temp_table(rt_key, "tmp_cfg_routing_tuples_38")
        if not magnet_index_expr or not self.get_relation_columns(magnet_index_expr):
            return 0

        def _ensure_rel(expr: Optional[str], empty_name: str, contract: Dict[str, str]) -> str:
            if expr and self.get_relation_columns(expr):
                return expr
            self.create_empty_contract_relation(empty_name, contract, is_view=True)
            return empty_name

        feat_s = _ensure_rel(magnet_features_expr, "tmp_empty_38_feat", ParquetContractValidator.get_super_magnet_features_contract())
        hw_s = _ensure_rel(hw_targets_expr, "tmp_empty_38_hw", ParquetContractValidator.get_highway_access_targets_contract())
        nuis_s = _ensure_rel(nuisances_expr, "tmp_empty_38_nuis", ParquetContractValidator.get_magnet_nuisances_res12_contract())
        orig_s = _ensure_rel(origins_res11_expr, "tmp_empty_38_orig", ParquetContractValidator.get_origins_res11_contract())
        omap_s = _ensure_rel(origin_map_expr, "tmp_empty_38_omap", ParquetContractValidator.get_origin_res12_to_res11_map_contract())
        t0d_s = _ensure_rel(targets_0d_expr, "tmp_empty_38_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract())
        t1d_s = _ensure_rel(targets_1d_expr, "tmp_empty_38_t1d", ParquetContractValidator.get_targets_1d_line_res11_contract())
        t2d_s1 = _ensure_rel(targets_2d_s1_expr, "tmp_empty_38_t2d_s1", ParquetContractValidator.get_targets_2d_single_street_contract())
        t2d_sn = _ensure_rel(targets_2d_sn_expr, "tmp_empty_38_t2d_sn", ParquetContractValidator.get_targets_2d_multi_street_contract())
        mac_s = _ensure_rel(macro_edges_expr, "tmp_empty_38_macro", ParquetContractValidator.get_macro_edges_res9_contract())
        prb_s = _ensure_rel(probes_expr, "tmp_empty_38_probes", ParquetContractValidator.get_transit_hub_probes_res9_contract())
        edges_s = _ensure_rel(tt_edges_expr, "tmp_empty_38_edges", ParquetContractValidator.get_tt_edges_res12_contract())
        pscores_s = _ensure_rel(pyramid_scores_expr, "tmp_empty_38_pscores", ParquetContractValidator.get_magnet_pyramid_scores_res12_contract())
        epoles_s = _ensure_rel(elected_poles_expr, "tmp_empty_38_epoles", ParquetContractValidator.get_elected_nms_poles_res11_contract())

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
            )
        )
        n_mag = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_road_magnets").fetchone()
        if not n_mag or int(n_mag[0]) == 0:
            return 0

        food_cfg = cfg_rows.get("gravity_food_walk", {})
        max_food_tt_s = int(float(food_cfg.get("max_tt_filter_s", "900") or 900))
        cfg_max_edge = int(self.config["compute_tt_matrix_res12.max_edge_tt_sec"])
        max_edge_sec = max([cfg_max_edge] + [int(p["contour"]) * 60 for p in self.config["global.routing_profiles"]])
        barrier_floor_m = (
            float(self.config["compute_tt_matrix_res12.barrier_floor_m"])
            if "compute_tt_matrix_res12.barrier_floor_m" in self.config
            else 15.0
        )

        s2 = (_TT_SQL_DIR / "02_tt_matrix_and_edges.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                tt_edges_expr=edges_s,
                macro_edges_expr=mac_s,
                max_edge_tt_sec=max_edge_sec,
                offset_walk_mps=float(self.config["compute_tt_matrix_res12.offset_walk_speed_mps"]),
                offset_bike_mps=float(self.config["compute_tt_matrix_res12.offset_bike_speed_mps"]),
                offset_auto_mps=float(self.config["compute_tt_matrix_res12.offset_auto_speed_mps"]),
                transit_wait_penalty_sec=int(self.config["compute_tt_matrix_res12.transit_wait_penalty_sec"]),
                transit_tram_rail_speed_mps=float(self.config["compute_tt_matrix_res12.transit_tram_rail_speed_mps"]),
                transit_bus_speed_mps=float(self.config["compute_tt_matrix_res12.transit_bus_speed_mps"]),
                circ_min_net_m=int(self.config["compute_tt_matrix_res12.circuity_min_net_dist_m"]),
                circ_min_euclid_m=float(self.config["compute_tt_matrix_res12.circuity_min_euclid_m"]),
                circ_max_euclid_m=float(self.config["compute_tt_matrix_res12.circuity_max_euclid_m"]),
                circ_max_cap=float(self.config["compute_tt_matrix_res12.circuity_max_cap"]),
                default_circ_walk=float(self.config["compute_tt_matrix_res12.default_circuity_walk"]),
                hansen_beta=float(self.config["compute_tt_matrix_res12.hansen_gravity_beta"]),
                max_food_tt_s=max_food_tt_s,
            )
        )
        n_edges = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_all_edges").fetchone()
        if not n_edges or int(n_edges[0]) == 0:
            return 0

        s3 = (_TT_SQL_DIR / "03_tt_matrix_pivot.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s3,
                output_table_name=output_table_name,
                probes_expr=prb_s,
                barrier_floor_m=barrier_floor_m,
                default_circ_walk=float(self.config["compute_tt_matrix_res12.default_circuity_walk"]),
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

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

        export_key = (
            "compute_tt_matrix_res12.export_ascii_reports"
            if "compute_tt_matrix_res12.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_tt_matrix_kpis_audit_report(reports_out_dir, output_table_name)
            return [rep_txt]
        return []
