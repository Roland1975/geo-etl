# core/mixins/prep_targets_2d_single_street/mixin_prep_targets_2d_single_audit.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class PrepTargets2dSingleAuditMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_targets_2d_single_street.parquet + 01_report_targets_2d_single_street_tiers.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_2d_single_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_2d_s1 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "prep_targets_2d_single_street.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_2d_s1"
        )

    def generate_prep_targets_2d_single_audit_report(
        self: Any,
        out_dir: Path,
        out_targets_2d_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_targets_2d_single_street.parquet and writes 01_report_targets_2d_single_street_tiers.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_targets_2d_single_street.parquet"
        report_txt = reports_dir / "01_report_targets_2d_single_street_tiers.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        q_audit = (
            f"WITH ent_agg AS ("
            f"SELECT entity_id, FIRST(entity_role) AS entity_role, FIRST(primary_cat) AS dim_1, FIRST(secondary_cat) AS dim_2, "
            f"FIRST(tuple_slug) AS tuple_slug, FIRST(tier_rule) AS tier_rule, MAX(raw_r11_cnt)::BIGINT AS raw_r11, "
            f"MAX(area_m2)::DOUBLE AS area_m2, BOOL_OR(has_true_bosa_door) AS has_addr, BOOL_OR(has_path_crossing) AS has_cross, "
            f"COUNT(*)::BIGINT AS retained_cnt FROM {out_targets_2d_table} GROUP BY 1"
            f") "
            f"SELECT entity_role, dim_1, dim_2, tuple_slug, COUNT(*)::BIGINT AS ent_cnt, "
            f"COUNT(*) FILTER (WHERE tier_rule LIKE 'R1%')::BIGINT AS kpi_r1, "
            f"COUNT(*) FILTER (WHERE tier_rule LIKE 'R2%')::BIGINT AS kpi_r2, "
            f"COUNT(*) FILTER (WHERE tier_rule LIKE 'R3%')::BIGINT AS kpi_r3, "
            f"ROUND(COALESCE(COUNT(*) FILTER (WHERE has_addr) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 1)::DOUBLE AS true_addr_pct, "
            f"ROUND(COALESCE(COUNT(*) FILTER (WHERE has_cross) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 1)::DOUBLE AS path_cross_pct, "
            f"ROUND(COALESCE(QUANTILE_CONT(area_m2, 0.90), 0.0), 1)::DOUBLE AS p90_area_m2, "
            f"SUM(raw_r11)::BIGINT AS raw_r11_sum, SUM(retained_cnt)::BIGINT AS retained_targets_sum, "
            f"ROUND(COALESCE(SUM(raw_r11) * 1.0 / NULLIF(SUM(retained_cnt), 0), 1.0), 2)::DOUBLE AS compression_gain_x "
            f"FROM ent_agg GROUP BY 1, 2, 3, 4 ORDER BY entity_role ASC, ent_cnt DESC, tuple_slug ASC"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), str(r[3]), f"{int(r[4]):,}",
                f"{int(r[5]):,}", f"{int(r[6]):,}", f"{int(r[7]):,}",
                f"{float(r[8]):.1f}%", f"{float(r[9]):.1f}%", f"{float(r[10]):.1f}",
                f"{int(r[11]):,} -> {int(r[12]):,}", f"{float(r[13]):.2f}x",
            )
            for r in pq_rows
        ]

        q_blind = (
            f"WITH qc_polys AS (SELECT entity_id, FIRST(tuple_slug) AS slug, FIRST(label) AS lbl, MAX(area_m2) AS area_m2 "
            f"FROM tmp_poly_qualified_candidates WHERE n_adjacent_streets = 1 "
            f"AND primary_cat IN ('park', 'recreation', 'education', 'medical') AND area_m2 > 5000.0 GROUP BY 1), "
            f"ent_chk AS (SELECT qc.entity_id, qc.slug, qc.lbl, ROUND(qc.area_m2, 1) AS area_m2, "
            f"COUNT(t.anchor_res11) AS tgt_cnt, COALESCE(BOOL_OR(t.has_true_bosa_door OR t.has_path_crossing), FALSE) AS has_qual "
            f"FROM qc_polys qc LEFT JOIN {out_targets_2d_table} t ON qc.entity_id = t.entity_id GROUP BY 1, 2, 3, 4) "
            f"SELECT slug, lbl, area_m2, tgt_cnt, has_qual FROM ent_chk "
            f"WHERE tgt_cnt = 0 OR NOT has_qual ORDER BY (tgt_cnt = 0) DESC, area_m2 DESC"
        )
        blind_rows = self.conn.execute(q_blind).fetchall()
        zero_rows = [r for r in blind_rows if int(r[3]) == 0]
        fac_rows = [r for r in blind_rows if int(r[3]) > 0 and not bool(r[4])]
        zero_entry_cnt, facade_only_cnt = len(zero_rows), len(fac_rows)
        fac_top5 = "; ".join(f"{r[1]} ({r[2]}m2) [{r[0]}]" for r in fac_rows[:5]) if fac_rows else "NONE"
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_LARGE_POLY_ZERO_ENTRY_OR_BLIND",
                f"zero_entry_gt5000m2={zero_entry_cnt} | facade_fallback_gt5000m2={facade_only_cnt} (top5={fac_top5})",
                "OK" if zero_entry_cnt == 0 else "WARN",
            )
        ]

        t1_str = format_ascii_table(
            (
                "Role", "Dim 1", "Dim 2", "Tuple_Slug", "Ent_Cnt", "KPI_R1(1-3@R11)", "KPI_R2(4-10@R11)",
                "KPI_R3(R10)", "True_Addr% (<=5m)", "Path_Cross% (<=5m)", "P90_Area_m2",
                "Raw_R11 -> Retained_Targets", "Compression_Gain_x",
            ),
            t1_rows or [("-", "-", "-", "-", "0", "0", "0", "0", "0.0%", "0.0%", "0.0", "0 -> 0", "1.00x")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 135,
                "REPORT 01 — STAGE 33: 2D SINGLE-STREET POLYGON TARGETS (s1_facade_tiers R1/R2@RES11, R3@RES10) & BOSA <=5M AUDIT",
                "=" * 135, "",
                "--- TABLE 1: 2D SINGLE-STREET TARGETS BY (ROLE, DIM 1, DIM 2, TUPLE_SLUG) & TIER BREAKDOWN ---", t1_str, "",
                "--- TABLE 2: LARGE POLYGON (>5000M2) BLIND / ZERO-ENTRY DIAGNOSTIC PROBE ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
