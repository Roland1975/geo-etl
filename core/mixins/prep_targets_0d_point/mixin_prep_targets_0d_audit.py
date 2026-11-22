# core/mixins/prep_targets_0d_point/mixin_prep_targets_0d_audit.py

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class PrepTargets0dAuditMixin:
    """
    [REG-VAL-05], [REG-VAL-08] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_targets_0d_point.parquet + 01_report_targets_0d_colocation_and_hygiene.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_0d_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "prep_targets_0d_point.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples"
        )

    def _build_cross_matrix_0d_rows(
        self: Any, out_targets_0d_table: str
    ) -> List[Tuple[str, ...]]:
        """1. Computes TABLE 3 cross-matrix by (Level_ID, Routing_Stratum, Quota_Group_Slug) for 0D_POINT & NMS_POLE."""
        q_cfg = (
            "CREATE OR REPLACE TEMP TABLE tmp_0d_audit_cfg_grps AS "
            "SELECT CASE TRIM(routing_stratum) WHEN 'STRATUM_0_DISCRETE_POLE' THEN 'LEVEL_0_DISCRETE' "
            "WHEN 'STRATUM_1_PROXIMITY_R11' THEN 'LEVEL_1_RES11_NMS' WHEN 'STRATUM_2_QUARTER_R10' THEN 'LEVEL_2_RES10_NMS' "
            "ELSE 'LEVEL_3_RES9_NMS' END AS level_id, TRIM(routing_stratum) AS routing_stratum, "
            "TRIM(quota_group_slug) AS quota_group_slug, TRIM(tuple_slug) AS tuple_slug, "
            "COALESCE(TRY_CAST(TRIM(knn_quota) AS INTEGER), 0) AS knn_q, "
            "COALESCE(TRY_CAST(TRIM(knn_safety_margin) AS INTEGER), 0) AS knn_m "
            "FROM tmp_cfg_routing_tuples WHERE UPPER(TRIM(geom_family)) = '0D_POINT' "
            "AND LOWER(TRIM(enabled)) = 'true' AND COALESCE(TRY_CAST(TRIM(knn_quota) AS INTEGER), 0) > 0"
        )
        self.conn.execute(q_cfg)
        q_mat = (
            f"SELECT c.level_id, c.routing_stratum, c.quota_group_slug, "
            f"COUNT(DISTINCT c.tuple_slug) AS cfg_tuples, COUNT(DISTINCT t.entity_id) AS qual_ents, "
            f"COUNT(t.entity_id) AS pre_pairs, COUNT(DISTINCT t.target_res11) AS post_anchors, "
            f"SUM(c.knn_q) / GREATEST(1, COUNT(t.entity_id) / GREATEST(1, COUNT(DISTINCT c.tuple_slug))) AS raw_q, "
            f"MAX(c.knn_q) AS grp_q, MAX(c.knn_m) AS grp_m "
            f"FROM tmp_0d_audit_cfg_grps c LEFT JOIN {out_targets_0d_table} t ON c.tuple_slug = t.tuple_slug "
            f"GROUP BY 1, 2, 3 ORDER BY 1 ASC, 3 ASC"
        )
        q_quotas = (
            "SELECT quota_group_slug, SUM(knn_q), SUM(knn_m), MAX(knn_q), MAX(knn_m) "
            "FROM tmp_0d_audit_cfg_grps GROUP BY 1"
        )
        q_map = {str(r[0]): (int(r[1]), int(r[2]), int(r[3]), int(r[4])) for r in self.conn.execute(q_quotas).fetchall()}
        rows_out: List[Tuple[str, ...]] = []
        tot_tu, tot_ent, tot_pre, tot_post, tot_qb, tot_mb, tot_qa, tot_ma = 0, 0, 0, 0, 0, 0, 0, 0
        for r in self.conn.execute(q_mat).fetchall():
            lvl, strat, grp = str(r[0]), str(r[1]), str(r[2])
            c_tu, q_en, pre_p, post_a = int(r[3]), int(r[4]), int(r[5]), int(r[6])
            qb, mb, qa, ma = q_map.get(grp, (0, 0, 0, 0))
            gain = ((pre_p - post_a) * 100.0 / pre_p) if pre_p > 0 else 0.0
            rows_out.append((
                lvl, strat, grp, f"{c_tu:,}", f"{q_en:,}", f"{pre_p:,}", f"{post_a:,}",
                f"{gain:.2f}%", f"{qb} (+{mb})={qb + mb}", f"{qa} (+{ma})={qa + ma}",
            ))
            tot_tu += c_tu
            tot_ent += q_en
            tot_pre += pre_p
            tot_post += post_a
            tot_qb += qb
            tot_mb += mb
            tot_qa += qa
            tot_ma += ma
        tot_gain = ((tot_pre - tot_post) * 100.0 / tot_pre) if tot_pre > 0 else 0.0
        rows_out.append((
            "TOTAL", "ALL_0D_STRATA", f"{len(q_map)}_GROUPS", f"{tot_tu:,}", f"{tot_ent:,}",
            f"{tot_pre:,}", f"{tot_post:,}", f"{tot_gain:.2f}%",
            f"{tot_qb} (+{tot_mb})={tot_qb + tot_mb}", f"{tot_qa} (+{tot_ma})={tot_qa + tot_ma}",
        ))
        return rows_out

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

        tot_rej_row = self.conn.execute(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE NOT is_hygiene_valid) FROM tmp_0d_candidates"
        ).fetchone() or (0, 0)
        cand_tot, rej_tot = int(tot_rej_row[0]), int(tot_rej_row[1])
        rej_rate = round((rej_tot * 100.0) / cand_tot, 2) if cand_tot > 0 else 0.0
        wiped_slugs = [
            str(r[0])
            for r in self.conn.execute(
                "SELECT tuple_slug FROM tmp_0d_candidates GROUP BY 1 "
                "HAVING COUNT(*) >= 5 AND COUNT(*) FILTER (WHERE is_hygiene_valid) = 0 ORDER BY 1 ASC"
            ).fetchall()
        ]
        slug_rows = self.conn.execute(
            "SELECT tuple_slug, COUNT(*) AS cnt FROM tmp_0d_candidates "
            "WHERE NOT is_hygiene_valid GROUP BY 1 ORDER BY cnt DESC, tuple_slug ASC LIMIT 8"
        ).fetchall()
        slug_str = ", ".join(f"{r[0]}:{int(r[1])}" for r in slug_rows) if slug_rows else "NONE"
        rej_rows = self.conn.execute(
            "SELECT tuple_slug, label, TRIM(street_lbl || CASE WHEN house_number != '' AND NOT CONTAINS(street_lbl, house_number) THEN ' ' || house_number ELSE '' END) "
            "FROM tmp_0d_candidates WHERE NOT is_hygiene_valid ORDER BY tuple_slug ASC, label ASC LIMIT 10"
        ).fetchall()
        rej_list_str = "; ".join(f"{str(r[1])[:22]} [{r[0]}]" for r in rej_rows) if rej_rows else "NONE"
        wiped_s = f" | wiped_100pct=({', '.join(wiped_slugs)})" if wiped_slugs else ""
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_SOVEREIGN_HYGIENE_REJECTED_POIS",
                f"rejected_pois={rej_tot:,}/{cand_tot:,} ({rej_rate:.2f}%) | top8_slugs=({slug_str}){wiped_s}",
                "WARN" if wiped_slugs else "OK",
            ),
            (
                "PROBE_SOVEREIGN_HYGIENE_SAMPLES",
                f"top10=({rej_list_str})",
                "OK",
            ),
        ]
        t3_rows = self._build_cross_matrix_0d_rows(out_targets_0d_table)

        t1_str = format_ascii_table(
            ("Role", "Primary_Cat", "Secondary_Cat", "Tuple_Slug", "Ent_Cnt", "Uniq_R11", "Coloc_%", "Med_Off"),
            t1_rows or [("-", "-", "-", "-", "0", "0", "0.00%", "0.00m")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        t3_str = format_ascii_table(
            (
                "Level_ID", "Routing_Stratum", "Quota_Group_Slug", "Tuples", "Entities",
                "Pre_Pairs", "Post_Anc", "Gain_%", "Q_Before", "Q_After",
            ),
            t3_rows,
        )
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 31: 0D POINT TARGETS (POI, TRANSIT_STOP & NMS_POLE) H3 RES 11 COLOCATION & SOVEREIGN HYGIENE AUDIT",
                "=" * 125, "",
                "--- TABLE 1: 0D POINT TARGETS BY (ENTITY_ROLE, PRIMARY_CAT, SECONDARY_CAT, TUPLE_SLUG) ---", t1_str, "",
                "--- TABLE 2: SOVEREIGN HYGIENE REJECTED POIS PROBE (PROBE_SOVEREIGN_HYGIENE_REJECTED_POIS) ---", t2_str, "",
                "--- TABLE 3: CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS (0D_POINT & NMS_POLE) ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
