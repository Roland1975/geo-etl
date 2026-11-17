# core/mixins/prep_targets_0d_point/mixin_prep_targets_0d_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class PrepTargets0dAuditMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_targets_0d_point.parquet + 01_report_targets_0d_colocation_and_hygiene.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_0d_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples and caches row dicts."""
        if getattr(self, "_routing_tuples_cfg_cache", None) is None:
            cfg_key = "prep_targets_0d_point.routing_tuples_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/routing_tuples_cfg.csv"
            self._routing_tuples_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_routing_tuples"
            )
        return self._routing_tuples_cfg_cache

    def generate_prep_targets_0d_audit_report(
        self: Any,
        out_dir: Path,
        out_targets_0d_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_targets_0d_point.parquet and writes 01_report_targets_0d_colocation_and_hygiene.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_targets_0d_point.parquet"
        report_txt = reports_dir / "01_report_targets_0d_colocation_and_hygiene.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        q_audit = (
            f"SELECT t.entity_role, COALESCE(cfg.primary_cat, 'unclassified')::VARCHAR AS primary_cat, "
            f"COALESCE(cfg.secondary_cat, 'unclassified')::VARCHAR AS secondary_cat, t.tuple_slug, "
            f"COUNT(*)::BIGINT AS ent_cnt, COUNT(DISTINCT t.target_res11)::BIGINT AS uniq_target_res11, "
            f"ROUND(COALESCE(COUNT(*) FILTER (WHERE t.is_colocated_origin_res11) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2)::DOUBLE AS colocated_origin_res11_pct, "
            f"ROUND(COALESCE(MEDIAN(t.d_tgt_offset_m), 0.0), 2)::DOUBLE AS med_offset_m "
            f"FROM {out_targets_0d_table} t "
            f"LEFT JOIN tmp_cfg_routing_tuples cfg ON t.tuple_slug = TRIM(cfg.tuple_slug) "
            f"GROUP BY 1, 2, 3, 4 ORDER BY t.entity_role ASC, ent_cnt DESC, t.tuple_slug ASC"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), str(r[3]),
                f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.2f}%", f"{float(r[7]):.2f}m",
            )
            for r in pq_rows
        ]

        rej_rows = self.conn.execute(
            "SELECT tuple_slug, label, TRIM(street_lbl || CASE WHEN house_number != '' AND NOT CONTAINS(street_lbl, house_number) THEN ' ' || house_number ELSE '' END) "
            "FROM tmp_0d_candidates WHERE NOT is_hygiene_valid ORDER BY tuple_slug ASC, label ASC"
        ).fetchall()
        rej_list_str = "; ".join(f"{r[1]} — {r[2]} [{r[0]}]" for r in rej_rows) if rej_rows else "NONE"
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_SOVEREIGN_HYGIENE_REJECTED_POIS",
                f"rejected_pois={len(rej_rows)} ({rej_list_str})",
                "OK",
            )
        ]

        t1_str = format_ascii_table(
            ("Entity_Role", "Primary_Cat", "Secondary_Cat", "Tuple_Slug", "Ent_Cnt", "Uniq_Target_Res11", "Colocated_Origin_Res11_Pct", "Med_Offset_m"),
            t1_rows or [("-", "-", "-", "-", "0", "0", "0.00%", "0.00m")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 31: 0D POINT TARGETS (POI & TRANSIT_STOP) H3 RES 11 COLOCATION & SOVEREIGN HYGIENE AUDIT",
                "=" * 125, "",
                "--- TABLE 1: 0D POINT TARGETS BY (ENTITY_ROLE, PRIMARY_CAT, SECONDARY_CAT, TUPLE_SLUG) ---", t1_str, "",
                "--- TABLE 2: SOVEREIGN HYGIENE REJECTED POIS PROBE (PROBE_SOVEREIGN_HYGIENE_REJECTED_POIS) ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
