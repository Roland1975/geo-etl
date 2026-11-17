# core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py
# VERSION ID: 05

from typing import Any, Dict, List, Tuple

from core.utils.utils_stats import format_ascii_table


class TtMatrixValhallaClientMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-39] Pure Python ASCII report formatter for Stage 38
    (compute_tt_matrix_res12) with zero SQL execution inside callback/helper methods.
    """
    config: Dict[str, Any]

    def format_tt_kpis_ascii_report(
        self,
        stats_rows: List[Tuple[Any, ...]],
        order_viol_cnt: int,
        total_magnets: int,
        top5_barrier_rows: List[Tuple[Any, ...]],
    ) -> str:
        """
        1. Formats Table 1 (42 numeric centrality KPI distributions), Table 2 (PROBE_TT_ORDER_VIOLATION),
           and Table 3 (PROBE_BARRIER_ENCLAVE_TOP5) into a pure ASCII report.
        """
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                str(r[1]),
                str(r[2]),
                f"{float(r[3]):.2f}%",
                f"{float(r[4]):.2f}",
                f"{float(r[5]):.2f}",
                f"{float(r[6]):.2f}",
                f"{float(r[7]):.2f}",
                f"{float(r[8]):.2f}",
            )
            for r in stats_rows
        ]
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_TT_ORDER_VIOLATION",
                f"violating_magnets={order_viol_cnt} / total_magnets={total_magnets:,} (checks tt1 <= tt2 and delta_tt3_tt1 >= 0)",
                "OK" if order_viol_cnt == 0 else "FAIL",
            )
        ]
        t3_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                str(r[1]),
                str(r[2]),
                f"{float(r[3]):.1f}m",
                f"{int(r[4])}m",
                f"{int(r[5])}s",
                f"{float(r[6]):.2f}x",
            )
            for r in top5_barrier_rows
        ]

        t1_str = format_ascii_table(
            (
                "KPI_Column",
                "Calc_Rule_Enum",
                "Routing_Mode",
                "Null_Pct",
                "Min",
                "P10",
                "Median",
                "P90",
                "Max",
            ),
            t1_rows or [("-", "-", "-", "0.00%", "0.00", "0.00", "0.00", "0.00", "0.00")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        t3_str = format_ascii_table(
            (
                "H3_Res12",
                "Street_FR",
                "Nearest_Park_Label",
                "Dist_Park_Perim_m",
                "D1_Park_Walk_m",
                "TT1_Park_Walk_s",
                "Barrier_Ratio_Park_Walk",
            ),
            t3_rows or [("-", "-", "-", "0.0m", "0m", "0s", "1.00x")],
        )
        return "\n".join([
            "=" * 125,
            "REPORT 01 — STAGE 38: DAAS CENTRALITY KPIS (0-HTTP SQL PIVOT), REDUNDANCY GAPS & BARRIER ENCLAVE ANOMALIES AUDIT",
            "=" * 125, "",
            "--- TABLE 1: CENTRALITY & ACCESSIBILITY KPI STATISTICAL DISTRIBUTION (wide_daas_kpis_cfg.csv) ---", t1_str, "",
            "--- TABLE 2: TRAVEL-TIME MONOTONICITY & REDUNDANCY INVARIANT PROBE (PROBE_TT_ORDER_VIOLATION) ---", t2_str, "",
            "--- TABLE 3: TOP 5 URBAN BARRIER & ENCLAVE ANOMALIES (PROBE_BARRIER_ENCLAVE_TOP5) ---", t3_str, "",
        ])
