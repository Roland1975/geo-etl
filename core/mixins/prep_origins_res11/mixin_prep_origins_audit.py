# core/mixins/prep_origins_res11/mixin_prep_origins_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class PrepOriginsAuditMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-43] Materializes audit_origins_res11.parquet and writes
    01_report_origins_res11_compression_and_offsets.txt with PROBE_OFFSET_OVER_80M.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def generate_prep_origins_audit_report(
        self: Any,
        out_dir: Path,
        out_origins_table: str,
        out_map_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_origins_res11.parquet and writes 01_report_origins_res11_compression_and_offsets.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_origins_res11.parquet"
        report_txt = reports_dir / "01_report_origins_res11_compression_and_offsets.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        max_alert_m = float(self.config["prep_origins_res11.max_offset_alert_m"])

        q_audit = (
            f"SELECT "
            f"(SELECT COUNT(*)::BIGINT FROM {out_map_table}) AS total_res12, "
            f"(SELECT COUNT(*)::BIGINT FROM {out_origins_table}) AS unique_origin_res11, "
            f"ROUND(COALESCE((SELECT COUNT(*) FROM {out_map_table}) * 1.0 / NULLIF((SELECT COUNT(*) FROM {out_origins_table}), 0), 1.0), 2)::DOUBLE AS compression_gain_x, "
            f"ROUND(COALESCE((SELECT COUNT(*) FILTER (WHERE is_true_intersection) * 100.0 / NULLIF(COUNT(*), 0) FROM {out_origins_table}), 0.0), 2)::DOUBLE AS pct_true_intersection, "
            f"ROUND(COALESCE((SELECT COUNT(*) FILTER (WHERE flow_direction = 'TWOWAY') * 100.0 / NULLIF(COUNT(*), 0) FROM {out_origins_table}), 0.0), 2)::DOUBLE AS pct_twoway, "
            f"ROUND(COALESCE((SELECT COUNT(*) FILTER (WHERE flow_direction IN ('ONEWAY_FWD', 'ONEWAY_REV')) * 100.0 / NULLIF(COUNT(*), 0) FROM {out_origins_table}), 0.0), 2)::DOUBLE AS pct_oneway, "
            f"ROUND(COALESCE((SELECT COUNT(*) FILTER (WHERE flow_direction = 'PEDESTRIAN_ONLY') * 100.0 / NULLIF(COUNT(*), 0) FROM {out_origins_table}), 0.0), 2)::DOUBLE AS pct_pedestrian_only, "
            f"ROUND(COALESCE((SELECT MEDIAN(d_orig_offset_m) FROM {out_map_table}), 0.0), 2)::DOUBLE AS median_offset_m, "
            f"ROUND(COALESCE((SELECT QUANTILE_CONT(d_orig_offset_m, 0.90) FROM {out_map_table}), 0.0), 2)::DOUBLE AS p90_offset_m, "
            f"ROUND(COALESCE((SELECT MAX(d_orig_offset_m) FROM {out_map_table}), 0.0), 2)::DOUBLE AS max_offset_m"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        r = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchone()
        t1_rows: List[Tuple[str, ...]] = [
            (
                f"{int(r[0]):,}", f"{int(r[1]):,}", f"{float(r[2]):.2f}x",
                f"{float(r[3]):.2f}%", f"{float(r[4]):.2f}%", f"{float(r[5]):.2f}%", f"{float(r[6]):.2f}%",
                f"{float(r[7]):.2f}m", f"{float(r[8]):.2f}m", f"{float(r[9]):.2f}m",
            )
        ] if r else [("0", "0", "1.00x", "0.00%", "0.00%", "0.00%", "0.00%", "0.00m", "0.00m", "0.00m")]

        over_cnt_row = self.conn.execute(
            f"SELECT COUNT(*), ROUND(COALESCE(MAX(d_orig_offset_m), 0.0), 2) FROM {out_map_table} WHERE d_orig_offset_m > {max_alert_m}"
        ).fetchone() or (0, 0.0)
        over_cnt, over_max = int(over_cnt_row[0]), float(over_cnt_row[1])
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_OFFSET_OVER_80M",
                f"cells_over_{max_alert_m:.1f}m={over_cnt} (max_observed={float(r[9]) if r else over_max:.2f}m <= {max_alert_m:.1f}m)",
                "OK" if over_cnt == 0 else "WARN",
            )
        ]

        t1_str = format_ascii_table(
            (
                "Total_Res12", "Unique_Origin_Res11", "Compression_Gain_x", "Pct_True_Intersection",
                "Pct_TWOWAY", "Pct_ONEWAY", "Pct_PEDESTRIAN_ONLY", "Median_Offset_m", "P90_Offset_m", "Max_Offset_m",
            ),
            t1_rows,
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 30: H3 RES 12 -> ORIGIN RES 11 COMPRESSION, DIRECTIONAL ANCHORS & OFFSET PENALTIES",
                "=" * 125, "",
                "--- TABLE 1: ORIGIN RES 11 COMPRESSION GAIN, DIRECTIONALITY & OFFSET DISTRIBUTION ---", t1_str, "",
                "--- TABLE 2: DIRECTIONAL OFFSET CEILING DIAGNOSTIC PROBE (PROBE_OFFSET_OVER_80M) ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
