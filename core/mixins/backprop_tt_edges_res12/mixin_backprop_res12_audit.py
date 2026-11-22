# core/mixins/backprop_tt_edges_res12/mixin_backprop_res12_audit.py

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class BackpropRes12AuditMixin:
    """
    [REG-VAL-05], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_backprop_res12.parquet + 01_report_backprop_res12_and_modes.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_37_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_37 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "backprop_tt_edges_res12.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_37"
        )

    def generate_backprop_res12_audit_report(
        self: Any,
        out_dir: Path,
        out_edges_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_backprop_res12.parquet and writes 01_report_backprop_res12_and_modes.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_backprop_res12.parquet"
        report_txt = reports_dir / "01_report_backprop_res12_and_modes.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        q_audit = (
            f"WITH r11_counts AS (SELECT mode, COUNT(*)::BIGINT AS edges_res11 FROM tmp_bp_res11_edges GROUP BY 1), "
            f"r12_stats AS (SELECT mode, COUNT(*)::BIGINT AS edges_res12, "
            f"COUNT(DISTINCT origin_res12)::BIGINT AS uniq_origins_res12, COUNT(DISTINCT target_res12)::BIGINT AS uniq_targets_res12, "
            f"COALESCE(MIN(travel_time_sec), 0)::INTEGER AS min_tt_s, "
            f"ROUND(COALESCE(QUANTILE_CONT(travel_time_sec, 0.10), 0.0), 1)::DOUBLE AS p10_tt_s, "
            f"ROUND(COALESCE(QUANTILE_CONT(travel_time_sec, 0.25), 0.0), 1)::DOUBLE AS p25_tt_s, "
            f"ROUND(COALESCE(MEDIAN(travel_time_sec), 0.0), 1)::DOUBLE AS p50_tt_s, "
            f"ROUND(COALESCE(QUANTILE_CONT(travel_time_sec, 0.75), 0.0), 1)::DOUBLE AS p75_tt_s, "
            f"ROUND(COALESCE(QUANTILE_CONT(travel_time_sec, 0.90), 0.0), 1)::DOUBLE AS p90_tt_s, "
            f"COALESCE(MAX(travel_time_sec), 0)::INTEGER AS max_tt_s FROM {out_edges_table} GROUP BY 1) "
            f"SELECT s.mode, COALESCE(r11.edges_res11, (SELECT edges_res11 FROM r11_counts WHERE mode = 'pedestrian'), 0)::BIGINT AS edges_res11, "
            f"s.edges_res12, ROUND(s.edges_res12 * 1.0 / NULLIF(COALESCE(r11.edges_res11, (SELECT edges_res11 FROM r11_counts WHERE mode = 'pedestrian'), 1), 0), 2)::DOUBLE AS amp_factor_x, "
            f"s.uniq_origins_res12, s.uniq_targets_res12, s.min_tt_s, s.p10_tt_s, s.p25_tt_s, s.p50_tt_s, s.p75_tt_s, s.p90_tt_s, s.max_tt_s "
            f"FROM r12_stats s LEFT JOIN r11_counts r11 ON s.mode = r11.mode ORDER BY s.mode ASC"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}x",
                f"{int(r[4]):,}", f"{int(r[5]):,}", f"{int(r[6])}s", f"{float(r[7]):.1f}s",
                f"{float(r[8]):.1f}s", f"{float(r[9]):.1f}s", f"{float(r[10]):.1f}s", f"{float(r[11]):.1f}s", f"{int(r[12])}s",
            )
            for r in pq_rows
        ]

        dup_row = self.conn.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT (origin_res12, target_res12, mode)), COUNT(*), "
            f"COUNT(*) FILTER (WHERE travel_time_sec < 0) FROM {out_edges_table}"
        ).fetchone() or (0, 0, 0)
        dup_cnt, tot_cnt, neg_cnt = int(dup_row[0]), int(dup_row[1]), int(dup_row[2])
        dup_pct = (dup_cnt * 100.0 / tot_cnt) if tot_cnt > 0 else 0.0
        mono_viol = sum(
            1 for r in pq_rows
            if not (0.0 <= float(r[6]) <= float(r[7]) <= float(r[8]) <= float(r[9]) <= float(r[10]) <= float(r[11]) <= float(r[12]))
        )
        max_orig = max((int(r[4]) for r in pq_rows), default=0)
        miss_by_mode = {str(r[0]): max_orig - int(r[4]) for r in pq_rows}
        max_miss = max(miss_by_mode.values(), default=0)
        miss_str = ", ".join(f"{m}=-{d}" for m, d in miss_by_mode.items() if d > 0) or "none"
        cov_status = "FAIL" if (neg_cnt > 0 or mono_viol > 0) else ("WARN" if (max_orig > 100 and max_miss > 0) else "OK")
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_DUPLICATE_RES12_EDGES",
                f"duplicate_edges={dup_cnt} / total_edges={tot_cnt:,} ({dup_pct:.2f}% duplicates on (origin_res12, target_res12, mode))",
                "OK" if dup_cnt == 0 else "FAIL",
            ),
            (
                "PROBE_RES12_ORIGIN_COVERAGE_AND_TT_ORDER",
                f"neg_tt_cnt={neg_cnt} | quantile_order_violations={mono_viol} (0 <= min <= p10 <= p25 <= p50 <= p75 <= p90 <= max) | max_origins_res12={max_orig:,} | missing_origins_by_mode=({miss_str})",
                cov_status,
            ),
        ]

        t1_str = format_ascii_table(
            (
                "Mode", "Edges_Res11", "Edges_Res12", "Amp_Factor_x", "Uniq_Origins_Res12", "Uniq_Targets_Res12",
                "Min_TT_s", "P10_TT_s", "P25_TT_s", "P50_TT_s", "P75_TT_s", "P90_TT_s", "Max_TT_s",
            ),
            t1_rows or [("-", "0", "0", "0.00x", "0", "0", "0s", "0.0s", "0.0s", "0.0s", "0.0s", "0.0s", "0s")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 37: ANALYTICAL BACKPROPAGATION (RES 11/9 -> RES 12), ONEWAY PENALTIES & TRANSIT SYNTHESIS AUDIT",
                "=" * 125, "",
                "--- TABLE 1: RES 11 -> RES 12 EDGE AMPLIFICATION & TRAVEL-TIME DISTRIBUTION BY MODE ---", t1_str, "",
                "--- TABLE 2: Z-ORDER & PRIMARY KEY UNIQUENESS PROBE (PROBE_DUPLICATE_RES12_EDGES) ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
