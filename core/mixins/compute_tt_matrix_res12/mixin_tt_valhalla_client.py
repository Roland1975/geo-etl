# core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py

from typing import Any, Dict, List, Optional, Set, Tuple

from core.utils.utils_stats import format_ascii_table

_STRUCTURAL_KPI_TARGETS = {"NONE", "central_hub", "ALL_LOCAL", "food_walk", "campus"}


class TtMatrixValhallaClientMixin:
    """
    [REG-VAL-05], [REG-VAL-08] & [GLOBAL-ARC-39] Pure Python ASCII report formatter for Stage 38
    (compute_tt_matrix_res12) with zero SQL execution inside callback/helper methods.
    """
    config: Dict[str, Any]

    def format_tt_kpis_ascii_report(
        self,
        stats_rows: List[Tuple[Any, ...]],
        order_viol_cnt: int,
        total_magnets: int,
        top5_barrier_rows: List[Tuple[Any, ...]],
        present_cat_keys: Optional[Set[str]] = None,
        kpi_target_map: Optional[Dict[str, str]] = None,
    ) -> str:
        """
        1. Formats Table 1 (SUMMARY_BY_LEVEL_STRATUM_AND_RATIO_FAMILY), Table 2 (FULL_DAAS_KPIS_DISTRIBUTION_TABLE),
           and Table 3 (PROBE_TT_MONOTONICITY_AND_BARRIER_TOP5) into a pure ASCII report.
        """
        grouped: Dict[Tuple[str, str, str], List[Tuple[float, float, float, float, float]]] = {}
        t2_rows: List[Tuple[str, ...]] = []
        q_viol_cnt = 0
        neg_min_kpis: List[str] = []
        real_dead_kpis: List[str] = []
        absent_geo_kpis: List[str] = []
        for r in stats_rows:
            if len(r) >= 15:
                col_n, lvl, strat, rule_e, r_mode = str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4])
                n_pct, u_pct, v_min, v_p10, v_p25, v_p50, v_p75, v_p90, v_max, v_mean = (float(x) for x in r[5:15])
            elif len(r) >= 13:
                col_n, lvl, strat, rule_e, r_mode = str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4])
                n_pct, u_pct, v_min, v_p10, v_p50, v_p90, v_max, v_mean = (float(x) for x in r[5:13])
                v_p25, v_p75 = v_p50, v_p50
            else:
                col_n, lvl, strat, rule_e, r_mode = str(r[0]), "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", str(r[1]), str(r[2])
                n_pct, v_min, v_p10, v_p50, v_p90, v_max = (float(x) for x in r[3:9])
                u_pct, v_p25, v_p75, v_mean = 100.0 - n_pct, v_p50, v_p50, v_p50
            if not (v_min <= v_p10 <= v_p25 <= v_p50 <= v_p75 <= v_p90 <= v_max):
                q_viol_cnt += 1
            if v_min < 0.0:
                neg_min_kpis.append(col_n)
            if n_pct >= 100.0:
                if (
                    present_cat_keys is not None
                    and kpi_target_map is not None
                    and col_n in kpi_target_map
                    and kpi_target_map[col_n] not in _STRUCTURAL_KPI_TARGETS
                    and kpi_target_map[col_n] not in present_cat_keys
                ):
                    absent_geo_kpis.append(col_n)
                else:
                    real_dead_kpis.append(col_n)
            grouped.setdefault((lvl, strat, rule_e), []).append((u_pct, v_p10, v_p50, v_p90, v_mean))
            t2_rows.append((
                col_n, lvl, strat, rule_e, r_mode,
                f"{n_pct:.2f}%", f"{u_pct:.2f}%", f"{v_min:.2f}", f"{v_p10:.2f}", f"{v_p25:.2f}",
                f"{v_p50:.2f}", f"{v_p75:.2f}", f"{v_p90:.2f}", f"{v_max:.2f}", f"{v_mean:.2f}",
            ))

        t1_rows: List[Tuple[str, ...]] = []
        for (lvl, strat, rule_e), vals in grouped.items():
            cnt = len(vals)
            t1_rows.append((
                lvl, strat, rule_e, f"{cnt}",
                f"{sum(v[0] for v in vals) / cnt:.2f}%",
                f"{sum(v[1] for v in vals) / cnt:.2f}",
                f"{sum(v[2] for v in vals) / cnt:.2f}",
                f"{sum(v[3] for v in vals) / cnt:.2f}",
                f"{sum(v[4] for v in vals) / cnt:.2f}",
            ))

        if order_viol_cnt > 0 or q_viol_cnt > 0 or len(neg_min_kpis) > 0 or (len(real_dead_kpis) > 0 and total_magnets >= 100):
            probe_status = "FAIL"
        elif len(absent_geo_kpis) > 0 and total_magnets >= 100:
            probe_status = "WARN"
        else:
            probe_status = "OK"
        t3_viol_rows: List[Tuple[str, ...]] = [(
            "PROBE_TT_ORDER_VIOLATION",
            (
                f"violating_magnets={order_viol_cnt} / total_magnets={total_magnets:,} | "
                f"quantile_order_violations={q_viol_cnt} | neg_min_kpis={len(neg_min_kpis)} | dead_null_kpis={len(real_dead_kpis)} | "
                f"absent_geo_kpis={len(absent_geo_kpis)} ({', '.join(absent_geo_kpis) or 'none'}) "
                f"(checks tt1 <= tt2, tt1_park_transit <= tt1_park_walk, tt >= 0, delta_tt3_tt1 >= 0, disp_ratio >= 1.0, barrier_ratio >= 1.0, min <= p10 <= p25 <= p50 <= p75 <= p90 <= max)"
            ),
            probe_status,
        )]
        t3_bar_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), f"{float(r[3]):.1f}m",
                f"{int(r[4])}m", f"{int(r[5])}s", f"{float(r[6]):.2f}x",
                f"{float(r[7]):.2f}x" if len(r) > 7 else "1.00x",
                f"{float(r[8]):.2f}x" if len(r) > 8 else "1.00x",
                f"{float(r[9]):.2f}x" if len(r) > 9 else "1.00x",
            )
            for r in top5_barrier_rows
        ]

        t1_str = format_ascii_table(
            ("Level_ID", "Routing_Stratum", "Calc_Rule_Enum", "KPIs_Cnt", "Uncapped_Pct", "P10", "P50", "P90", "Mean"),
            t1_rows or [("-", "-", "-", "0", "0.00%", "0.00", "0.00", "0.00", "0.00")],
        )
        t2_str = format_ascii_table(
            ("KPI_Column", "Level_ID", "Routing_Stratum", "Calc_Rule_Enum", "Routing_Mode", "Null_Pct", "Uncapped_Pct", "Min", "P10", "P25", "Median", "P75", "P90", "Max", "Mean"),
            t2_rows or [("-", "-", "-", "-", "-", "0.00%", "0.00%", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00")],
        )
        t3_v_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_viol_rows)
        t3_b_str = format_ascii_table(
            (
                "H3_Res12", "Street_FR", "Nearest_Park_Label", "Dist_Park_Perim_m", "D1_Park_Walk_m", "TT1_Park_Walk_s",
                "Barrier_Ratio_Park_Walk", "Barrier_Ratio_Campus_Walk", "Barrier_Ratio_N1_Retail_Walk", "Barrier_Ratio_N2_Quarter_Walk",
            ),
            t3_bar_rows or [("-", "-", "-", "0.0m", "0m", "0s", "1.00x", "1.00x", "1.00x", "1.00x")],
        )
        return "\n".join([
            "=" * 125,
            "REPORT 01 — STAGE 38: DAAS CENTRALITY KPIS (75 COLS, 0-HTTP SQL PIVOT), 4 RATIO FAMILIES & BARRIER ENCLAVE AUDIT",
            "=" * 125, "",
            "--- TABLE 1: SUMMARY_BY_LEVEL_STRATUM_AND_RATIO_FAMILY (Level_ID x Routing_Stratum x Calc_Rule_Enum) ---", t1_str, "",
            "--- TABLE 2: FULL_DAAS_KPIS_DISTRIBUTION_TABLE (71 Numeric Centrality KPIs & Ratios) ---", t2_str, "",
            "--- TABLE 3: PROBE_TT_MONOTONICITY_AND_BARRIER_TOP5 (PROBE_TT_ORDER_VIOLATION & PROBE_BARRIER_ENCLAVE_TOP5) ---",
            t3_v_str, "", t3_b_str, "",
        ])
