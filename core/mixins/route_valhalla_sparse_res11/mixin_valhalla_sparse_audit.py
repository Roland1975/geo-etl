# core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class ValhallaSparseAuditMixin:
    """
    [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-08] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_valhalla_sparse_efficiency.parquet + 01_report_valhalla_sparse_and_shortcircuits.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    _last_valhalla_reqs_cnt: int
    _last_valhalla_http_sec: float

    def get_routing_tuples_35_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_35 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "route_valhalla_sparse_res11.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_35"
        )

    def _build_cross_matrix_35_rows(self: Any) -> List[Tuple[str, ...]]:
        """1. Computes TABLE 4 cross-matrix by (Level_ID, Routing_Stratum, Quota_Group_Slug) across unified targets 31..34."""
        q_cfg = (
            "CREATE OR REPLACE TEMP TABLE tmp_35_audit_cfg_grps AS "
            "SELECT CASE TRIM(routing_stratum) WHEN 'STRATUM_0_DISCRETE_POLE' THEN 'LEVEL_0_DISCRETE' "
            "WHEN 'STRATUM_1_PROXIMITY_R11' THEN 'LEVEL_1_RES11_NMS' WHEN 'STRATUM_2_QUARTER_R10' THEN 'LEVEL_2_RES10_NMS' "
            "ELSE 'LEVEL_3_RES9_NMS' END AS level_id, TRIM(routing_stratum) AS routing_stratum, "
            "TRIM(quota_group_slug) AS quota_group_slug, TRIM(tuple_slug) AS tuple_slug, "
            "COALESCE(TRY_CAST(TRIM(knn_quota) AS INTEGER), 0) AS knn_q, "
            "COALESCE(TRY_CAST(TRIM(knn_safety_margin) AS INTEGER), 0) AS knn_m "
            "FROM tmp_cfg_routing_tuples_35 WHERE LOWER(TRIM(enabled)) = 'true' "
            "AND TRIM(routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10') "
            "AND COALESCE(TRY_CAST(TRIM(knn_quota) AS INTEGER), 0) > 0"
        )
        self.conn.execute(q_cfg)
        q_quotas = (
            "SELECT quota_group_slug, SUM(knn_q), SUM(knn_m), MAX(knn_q), MAX(knn_m) "
            "FROM tmp_35_audit_cfg_grps GROUP BY 1"
        )
        q_map = {str(r[0]): (int(r[1]), int(r[2]), int(r[3]), int(r[4])) for r in self.conn.execute(q_quotas).fetchall()}
        q_mat = (
            "SELECT c.level_id, c.routing_stratum, c.quota_group_slug, "
            "COUNT(DISTINCT c.tuple_slug) AS cfg_tuples, COUNT(DISTINCT u.entity_id) AS qual_ents, "
            "COUNT(u.anchor_res11) AS pre_pairs, COUNT(DISTINCT u.anchor_res11) AS post_anchors "
            "FROM tmp_35_audit_cfg_grps c LEFT JOIN tmp_unified_entity_targets u ON c.tuple_slug = u.tuple_slug "
            "GROUP BY 1, 2, 3 ORDER BY 1 ASC, 3 ASC"
        )
        rows_out: List[Tuple[str, ...]] = []
        tot_tu, tot_ent, tot_pre, tot_post, tot_qb, tot_mb, tot_qa, tot_ma = 0, 0, 0, 0, 0, 0, 0, 0
        s0_tu, s0_ent, s0_pre, s0_post, s0_qb, s0_mb, s0_qa, s0_ma, s0_grps = 0, 0, 0, 0, 0, 0, 0, 0, 0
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
            if strat == "STRATUM_0_DISCRETE_POLE":
                s0_grps += 1
                s0_tu += c_tu
                s0_ent += q_en
                s0_pre += pre_p
                s0_post += post_a
                s0_qb += qb
                s0_mb += mb
                s0_qa += qa
                s0_ma += ma
        s0_gain = ((s0_pre - s0_post) * 100.0 / s0_pre) if s0_pre > 0 else 0.0
        rows_out.append((
            "SUBTOTAL_LEVEL_0", "STRATUM_0_DISCRETE_POLE", f"{s0_grps}_GROUPS", f"{s0_tu:,}", f"{s0_ent:,}",
            f"{s0_pre:,}", f"{s0_post:,}", f"{s0_gain:.2f}%",
            f"{s0_qb} (+{s0_mb})={s0_qb + s0_mb}", f"{s0_qa} (+{s0_ma})={s0_qa + s0_ma}",
        ))
        tot_gain = ((tot_pre - tot_post) * 100.0 / tot_pre) if tot_pre > 0 else 0.0
        rows_out.append((
            "TOTAL", "ALL_SPARSE_STRATA", f"{len(q_map)}_GROUPS", f"{tot_tu:,}", f"{tot_ent:,}",
            f"{tot_pre:,}", f"{tot_post:,}", f"{tot_gain:.2f}%",
            f"{tot_qb} (+{tot_mb})={tot_qb + tot_mb}", f"{tot_qa} (+{tot_ma})={tot_qa + tot_ma}",
        ))
        return rows_out

    def _build_block_res8_impact_rows(self: Any) -> List[Tuple[str, ...]]:
        """1. Computes TABLE 5 per-block_res8 target distribution across Level 0, Level 1, Level 2 and Total."""
        q_prep2 = (
            "CREATE OR REPLACE TEMP TABLE tmp_35_blk_seg_knn AS "
            "WITH cands AS (SELECT block_res8, quota_group_slug, tuple_slug, entity_id, target_res11, d2, "
            "knn_quota + knn_safety_margin AS k_lim, "
            "CASE WHEN routing_stratum = 'STRATUM_0_DISCRETE_POLE' AND starts_with(quota_group_slug, 'edu_') THEN 'LEVEL_0_EDU_5_GROUPS' "
            "WHEN routing_stratum = 'STRATUM_0_DISCRETE_POLE' THEN 'LEVEL_0_HEALTH_TRANSIT_ROAD' "
            "WHEN routing_stratum = 'STRATUM_1_PROXIMITY_R11' THEN 'LEVEL_1_NMS_RES11' ELSE 'LEVEL_2_NMS_RES10' END AS seg "
            "FROM tmp_sparse_blk_knn_cands), "
            "raw_t AS (SELECT block_res8, seg, target_res11 FROM cands "
            "QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= k_lim), "
            "ded_g AS (SELECT * FROM cands "
            "QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1), "
            "knn_g AS (SELECT block_res8, seg, target_res11 FROM ded_g "
            "QUALIFY row_number() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= k_lim) "
            "SELECT 'RAW' AS kind, block_res8, seg, target_res11 FROM raw_t "
            "UNION ALL SELECT 'DEDUP' AS kind, block_res8, seg, target_res11 FROM knn_g"
        )
        self.conn.execute(q_prep2)
        d0_row = self.conn.execute(
            "SELECT ROUND(COALESCE(COUNT(*) FILTER (WHERE is_short_circuit_d0) * 100.0 / NULLIF(COUNT(*), 0), 0.0), 2) FROM tmp_all_candidate_edges_res11"
        ).fetchone()
        d0_pct = float(d0_row[0]) if (d0_row and d0_row[0] is not None) else 0.0
        reqs_cnt, http_sec = int(self._last_valhalla_reqs_cnt), float(self._last_valhalla_http_sec)
        segs = [
            ("LEVEL_0_EDU_5_GROUPS", "seg = 'LEVEL_0_EDU_5_GROUPS'"),
            ("LEVEL_0_HEALTH_TRANSIT_ROAD", "seg = 'LEVEL_0_HEALTH_TRANSIT_ROAD'"),
            ("LEVEL_1_NMS_RES11", "seg = 'LEVEL_1_NMS_RES11'"),
            ("LEVEL_2_NMS_RES10", "seg = 'LEVEL_2_NMS_RES10'"),
            ("ALL_SPARSE_STRATA_TOTAL", "TRUE"),
        ]
        out_rows: List[Tuple[str, ...]] = []
        for seg_lbl, cond in segs:
            q_s = (
                f"WITH blks AS (SELECT DISTINCT block_res8 FROM tmp_sparse_origins), "
                f"per_b AS (SELECT b.block_res8, "
                f"COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW' AND ({cond})) AS raw_c, "
                f"COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP' AND ({cond})) AS ded_a "
                f"FROM blks b LEFT JOIN tmp_35_blk_seg_knn s ON b.block_res8 = s.block_res8 GROUP BY 1) "
                f"SELECT COUNT(*), ROUND(COALESCE(AVG(raw_c), 0.0), 2), ROUND(COALESCE(AVG(ded_a), 0.0), 2), "
                f"COALESCE(MIN(ded_a), 0), COALESCE(CAST(ROUND(QUANTILE_CONT(ded_a, 0.50)) AS INTEGER), 0), "
                f"COALESCE(CAST(ROUND(QUANTILE_CONT(ded_a, 0.90)) AS INTEGER), 0), COALESCE(MAX(ded_a), 0) FROM per_b"
            )
            sr = self.conn.execute(q_s).fetchone()
            b_cnt = int(sr[0]) if sr else 0
            m_raw, m_ded = (float(sr[1]), float(sr[2])) if sr else (0.0, 0.0)
            mn_a, p50_a, p90_a, mx_a = (int(sr[3]), int(sr[4]), int(sr[5]), int(sr[6])) if sr else (0, 0, 0, 0)
            http_str = f"{reqs_cnt:,} reqs / {http_sec:.2f}s" if seg_lbl == "ALL_SPARSE_STRATA_TOTAL" else "-"
            out_rows.append((
                seg_lbl, f"{b_cnt:,}", f"{m_raw:.2f}", f"{m_ded:.2f}",
                f"{mn_a}", f"{p50_a}", f"{p90_a}", f"{mx_a}", f"{d0_pct:.2f}%", http_str,
            ))
        return out_rows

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
                str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}%",
                f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.2f}%",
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
            f"SELECT origin_res11, target_res11, mode, ROUND(network_dist_m / NULLIF(euclid_dist_m, 0.0), 2) AS circ, COUNT(*) OVER () "
            f"FROM tmp_all_candidate_edges_res11 "
            f"WHERE is_accepted AND ((mode != 'auto' AND euclid_dist_m >= 100.0) OR (mode = 'auto' AND euclid_dist_m >= 250.0)) "
            f"AND (network_dist_m / NULLIF(euclid_dist_m, 0.0)) > {ext_circ} ORDER BY circ DESC LIMIT 5"
        ).fetchall()
        circ_tot = int(circ_rows[0][4]) if circ_rows else 0
        circ_str = "; ".join(f"{r[0]}->{r[1]}[{r[2]}]={float(r[3]):.2f}x" for r in circ_rows) if circ_rows else "NONE"

        island_rows = self.conn.execute(
            f"WITH queried_tgts AS ("
            f"SELECT DISTINCT target_res11 FROM tmp_sparse_block_tgts_flat "
            f"WHERE target_res11 IN (SELECT target_res11 FROM tmp_all_candidate_edges_res11 WHERE slug_rk <= max_knn_quota) "
            f"UNION SELECT DISTINCT target_res11 FROM tmp_shortcircuit_d0_edges_res11"
            f"), accepted_tgts AS (SELECT DISTINCT target_res11 FROM {out_sparse_table}) "
            f"SELECT t.target_res11, t.primary_slug FROM tmp_unique_target_anchors_res11 t "
            f"JOIN queried_tgts q ON t.target_res11 = q.target_res11 "
            f"LEFT JOIN accepted_tgts e ON t.target_res11 = e.target_res11 "
            f"WHERE e.target_res11 IS NULL ORDER BY t.target_res11 ASC"
        ).fetchall()
        pruned_row = self.conn.execute(
            f"SELECT COUNT(*) FROM tmp_unique_target_anchors_res11 t "
            f"LEFT JOIN (SELECT DISTINCT target_res11 FROM {out_sparse_table}) e ON t.target_res11 = e.target_res11 "
            f"WHERE e.target_res11 IS NULL"
        ).fetchone() or (0,)
        unreachable_queried_cnt = len(island_rows)
        knn_cluster_pruned_cnt = max(0, int(pruned_row[0]) - unreachable_queried_cnt)
        island_str = "; ".join(f"{r[0]}[{r[1]}]" for r in island_rows[:5]) if island_rows else "NONE"
        knn_row = self.conn.execute(
            "WITH acc AS (SELECT DISTINCT o.block_res8, e.target_res11 FROM tmp_all_candidate_edges_res11 e "
            "JOIN tmp_sparse_origins o ON e.origin_res11 = o.origin_res11 WHERE e.is_accepted), "
            "slots AS (SELECT c.block_res8, c.quota_group_slug, COUNT(DISTINCT c.target_res11) AS avail_a, "
            "MAX(c.knn_quota) AS knn_q, COUNT(DISTINCT a.target_res11) AS acc_a FROM tmp_sparse_blk_knn_cands c "
            "JOIN tmp_sparse_block_tgts_flat f ON c.block_res8 = f.block_res8 AND c.target_res11 = f.target_res11 "
            "LEFT JOIN acc a ON c.block_res8 = a.block_res8 AND c.target_res11 = a.target_res11 GROUP BY 1, 2) "
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE acc_a < LEAST(avail_a, knn_q)) FROM slots"
        ).fetchone() or (0, 0)
        tot_slots, under_slots = int(knn_row[0]), int(knn_row[1])
        t3_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_EXTREME_CIRCUITY_AND_ISLANDS",
                f"extreme_circuity_cnt(>={ext_circ:.1f}x)={circ_tot:,} | extreme_circuity_top5={circ_str} | unreachable_queried_targets={unreachable_queried_cnt} ({island_str}) | knn_cluster_pruned_anchors={knn_cluster_pruned_cnt}",
                "OK" if unreachable_queried_cnt == 0 else "WARN",
            ),
            (
                "PROBE_KNN_QUOTA_FULFILLMENT",
                f"evaluated_slots={tot_slots:,} | under_quota_slots={under_slots:,} ([REG-VAL-07] accepted < LEAST(available_anchors, knn_quota))",
                "OK" if under_slots == 0 else "WARN",
            ),
        ]
        t4_rows = self._build_cross_matrix_35_rows()
        t5_rows = self._build_block_res8_impact_rows()

        t1_str = format_ascii_table(
            ("Mode", "Total_Candidate_Pairs", "ShortCircuited_d0_Pairs", "ShortCircuited_d0_Pct", "Valhalla_HTTP_Pairs", "Accepted_Within_MaxS_Pairs", "Post_Valhalla_Rejected_Pct"),
            t1_rows or [("-", "0", "0", "0.00%", "0", "0", "0.00%")],
        )
        t2_str = format_ascii_table(("Tuple_Slug", "Mode", "Valhalla_HTTP_Pairs", "Rejected_Pairs", "Post_Valhalla_Rejected_Pct"), t2_rows)
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        t4_str = format_ascii_table(
            ("Level_ID", "Routing_Stratum", "Quota_Group_Slug", "Cfg_Tuples", "Qual_Entities", "Pre_Mut_Pairs", "Post_Mut_Anchors", "Intra_Cell_Gain_Pct", "Quota_Before_Sum", "Quota_After_Grp"),
            t4_rows,
        )
        t5_str = format_ascii_table(
            ("Level_Segment", "Blocks_Res8", "Mean_Raw_Cands", "Mean_Dedup_Anchors", "Min_Anchors", "P50_Anchors", "P90_Anchors", "Max_Anchors", "ShortCircuit_d0_Pct", "Valhalla_HTTP_Reqs_Sec"),
            t5_rows,
        )
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 35: SPARSE H3 RES 11 VALHALLA MATRIX ROUTING, D=0 SHORT-CIRCUITS & MODAL PRUNING AUDIT",
                "=" * 125, "",
                "--- TABLE 1: SPARSE VALHALLA MATRIX EFFICIENCY & D=0 SHORT-CIRCUIT KPI BY MODE ---", t1_str, "",
                f"--- TABLE 2: TUPLES EXCEEDING POST-VALHALLA REJECTION THRESHOLD (> {warn_pct:.1f}%) ---", t2_str, "",
                "--- TABLE 3: EXTREME CIRCUITY & UNREACHABLE ISLANDS DIAGNOSTIC PROBE (PROBE_EXTREME_CIRCUITY_AND_ISLANDS) ---", t3_str, "",
                "--- TABLE 4: CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS (UNIFIED TARGETS 31..34) ---", t4_str, "",
                "--- TABLE 5: VALHALLA_TARGETS_IMPACT_PER_BLOCK_RES8 ---", t5_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
