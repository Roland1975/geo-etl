# core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class ValhallaSparseAuditMixin:
    """
    [REG-VAL-05], [REG-VAL-06] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_valhalla_sparse_efficiency.parquet + 01_report_valhalla_sparse_and_shortcircuits.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_35_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_35 and caches row dicts."""
        if getattr(self, "_routing_tuples_35_cfg_cache", None) is None:
            cfg_key = "route_valhalla_sparse_res11.routing_tuples_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/routing_tuples_cfg.csv"
            self._routing_tuples_35_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_routing_tuples_35"
            )
        return self._routing_tuples_35_cfg_cache

    def generate_valhalla_sparse_audit_report(
        self: Any,
        out_dir: Path,
        out_sparse_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_valhalla_sparse_efficiency.parquet and writes 01_report_valhalla_sparse_and_shortcircuits.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_valhalla_sparse_efficiency.parquet"
        report_txt = reports_dir / "01_report_valhalla_sparse_and_shortcircuits.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        warn_pct = float(self.config["route_valhalla_sparse_res11.post_valhalla_reject_warn_pct"])
        ext_circ = float(self.config["route_valhalla_sparse_res11.extreme_circuity_threshold"])

        q_audit = (
            "SELECT mode, "
            "COUNT(*)::BIGINT AS total_candidate_pairs, "
            "COUNT(*) FILTER (WHERE is_short_circuit_d0)::BIGINT AS short_circuited_d0_pairs, "
            "ROUND(COALESCE(COUNT(*) FILTER (WHERE is_short_circuit_d0) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2)::DOUBLE AS short_circuited_d0_pct, "
            "COUNT(*) FILTER (WHERE NOT is_short_circuit_d0)::BIGINT AS valhalla_http_pairs, "
            "COUNT(*) FILTER (WHERE is_accepted)::BIGINT AS accepted_within_max_s_pairs, "
            "ROUND(COALESCE(COUNT(*) FILTER (WHERE NOT is_accepted) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE NOT is_short_circuit_d0), 0), 0.0), 2)::DOUBLE AS post_valhalla_rejected_pct "
            "FROM tmp_all_candidate_edges_res11 GROUP BY 1 ORDER BY mode ASC"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                f"{int(r[1]):,}",
                f"{int(r[2]):,}",
                f"{float(r[3]):.2f}%",
                f"{int(r[4]):,}",
                f"{int(r[5]):,}",
                f"{float(r[6]):.2f}%",
            )
            for r in pq_rows
        ]

        q_warn = (
            f"SELECT primary_slug, mode, COUNT(*) FILTER (WHERE NOT is_short_circuit_d0) AS http_pairs, "
            f"COUNT(*) FILTER (WHERE NOT is_accepted) AS rej_pairs, "
            f"ROUND(COALESCE(COUNT(*) FILTER (WHERE NOT is_accepted) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE NOT is_short_circuit_d0), 0), 0.0), 2) AS rej_pct "
            f"FROM tmp_all_candidate_edges_res11 GROUP BY 1, 2 "
            f"HAVING rej_pct > {warn_pct} ORDER BY rej_pct DESC, primary_slug ASC LIMIT 15"
        )
        warn_rows = self.conn.execute(q_warn).fetchall()
        t2_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}", f"{float(r[4]):.2f}%")
            for r in warn_rows
        ] or [("NONE", "-", "0", "0", "0.00%")]

        circ_rows = self.conn.execute(
            f"SELECT origin_res11, target_res11, mode, ROUND(network_dist_m / NULLIF(euclid_dist_m, 0.0), 2) AS circ "
            f"FROM tmp_all_candidate_edges_res11 "
            f"WHERE is_accepted AND ((mode != 'auto' AND euclid_dist_m >= 100.0) OR (mode = 'auto' AND euclid_dist_m >= 250.0)) "
            f"AND (network_dist_m / NULLIF(euclid_dist_m, 0.0)) > {ext_circ} "
            f"ORDER BY circ DESC LIMIT 5"
        ).fetchall()
        circ_str = "; ".join(f"{r[0]}->{r[1]}[{r[2]}]={float(r[3]):.2f}x" for r in circ_rows) if circ_rows else "NONE"

        island_rows = self.conn.execute(
            f"SELECT t.target_res11, t.primary_slug FROM tmp_unique_target_anchors_res11 t "
            f"LEFT JOIN (SELECT DISTINCT target_res11 FROM {out_sparse_table}) e ON t.target_res11 = e.target_res11 "
            f"WHERE e.target_res11 IS NULL ORDER BY t.target_res11 ASC LIMIT 10"
        ).fetchall()
        island_str = "; ".join(f"{r[0]}[{r[1]}]" for r in island_rows) if island_rows else "NONE"
        t3_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_EXTREME_CIRCUITY_AND_ISLANDS",
                f"extreme_circuity_top5(>={ext_circ:.1f}x)={circ_str} | unreachable_target_res11={len(island_rows)} ({island_str})",
                "OK" if not island_rows else "WARN",
            )
        ]

        t1_str = format_ascii_table(
            (
                "Mode",
                "Total_Candidate_Pairs",
                "ShortCircuited_d0_Pairs",
                "ShortCircuited_d0_Pct",
                "Valhalla_HTTP_Pairs",
                "Accepted_Within_MaxS_Pairs",
                "Post_Valhalla_Rejected_Pct",
            ),
            t1_rows or [("-", "0", "0", "0.00%", "0", "0", "0.00%")],
        )
        t2_str = format_ascii_table(
            ("Tuple_Slug", "Mode", "Valhalla_HTTP_Pairs", "Rejected_Pairs", "Post_Valhalla_Rejected_Pct"),
            t2_rows,
        )
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 35: SPARSE H3 RES 11 VALHALLA MATRIX ROUTING, D=0 SHORT-CIRCUITS & MODAL PRUNING AUDIT",
                "=" * 125, "",
                "--- TABLE 1: SPARSE VALHALLA MATRIX EFFICIENCY & D=0 SHORT-CIRCUIT KPI BY MODE ---", t1_str, "",
                f"--- TABLE 2: TUPLES EXCEEDING POST-VALHALLA REJECTION THRESHOLD (> {warn_pct:.1f}%) ---", t2_str, "",
                "--- TABLE 3: EXTREME CIRCUITY & UNREACHABLE ISLANDS DIAGNOSTIC PROBE (PROBE_EXTREME_CIRCUITY_AND_ISLANDS) ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
