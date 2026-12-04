# core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import pyarrow as pa

from core.utils.utils_stats import format_ascii_table


class ValhallaSparseAuditMixin:
    """
    [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-08] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB,
    accumulates per-wave audit stats in O(1) RAM, and emits audit_valhalla_sparse_efficiency.parquet + ASCII report.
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
        return self._build_stratum_level_cross_matrix(
            cfg_table="tmp_cfg_routing_tuples_35",
            cfg_where=(
                "LOWER(TRIM(enabled)) = 'true' "
                "AND TRIM(routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10') "
                "AND CAST(TRIM(knn_quota) AS INTEGER) > 0"
            ),
            tmp_cfg_table="tmp_35_audit_cfg_grps",
            target_table="tmp_unified_entity_targets",
            pre_col="anchor_res11",
            post_col="anchor_res11",
            total_stratum_label="ALL_SPARSE_STRATA",
            include_l0_subtotal=True,
        )

    def accumulate_wave_sparse_audit(self: Any, wave_state: Dict[str, Any], out_wave_table: str) -> None:
        """1. Incrementally accumulates Stage 35 Table 1, 2, 3 and Table 5 block_res8 stats for the active H3 Res 6 wave."""
        mode_agg: Dict[str, List[int]] = wave_state.setdefault("mode_agg", {})
        slug_agg: Dict[Tuple[str, str], List[int]] = wave_state.setdefault("slug_agg", {})
        circ_top5: List[Tuple[int, int, str, float]] = wave_state.setdefault("circ_top5", [])
        queried_tgts: Set[int] = wave_state.setdefault("queried_tgts", set())
        accepted_tgts: Set[int] = wave_state.setdefault("accepted_tgts", set())
        under_by_grp: Dict[str, int] = wave_state.setdefault("under_by_grp", {})
        for k, v in (("circ_tot", 0), ("tot_slots", 0), ("under_slots", 0), ("blk_init", False)):
            wave_state.setdefault(k, v)
        blk_init = bool(wave_state["blk_init"])
        ext_circ = float(self.config["route_valhalla_sparse_res11.extreme_circuity_threshold"])
        circ_min_soft = float(self.config["route_valhalla_sparse_res11.circuity_min_euclid_soft_m"])
        circ_min_auto = float(self.config["route_valhalla_sparse_res11.circuity_min_euclid_auto_m"])

        q_m = (
            "SELECT mode, COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE is_short_circuit_d0)::BIGINT, "
            "COUNT(*) FILTER (WHERE NOT is_short_circuit_d0)::BIGINT, "
            "COUNT(*) FILTER (WHERE is_accepted)::BIGINT, COUNT(*) FILTER (WHERE NOT is_accepted)::BIGINT "
            "FROM tmp_all_candidate_edges_res11 GROUP BY 1"
        )
        for m, tot, d0, http, acc, rej in self.conn.execute(q_m).fetchall():
            cur = mode_agg.setdefault(str(m), [0, 0, 0, 0, 0])
            cur[0] += int(tot); cur[1] += int(d0); cur[2] += int(http); cur[3] += int(acc); cur[4] += int(rej)

        q_s = (
            "SELECT primary_slug, mode, COUNT(*) FILTER (WHERE NOT is_short_circuit_d0)::BIGINT, "
            "COUNT(*) FILTER (WHERE NOT is_accepted)::BIGINT FROM tmp_all_candidate_edges_res11 GROUP BY 1, 2"
        )
        for slug, m, http, rej in self.conn.execute(q_s).fetchall():
            sc = slug_agg.setdefault((str(slug), str(m)), [0, 0])
            sc[0] += int(http); sc[1] += int(rej)

        c_rows = self.conn.execute(
            f"SELECT origin_res11, target_res11, mode, ROUND(network_dist_m / NULLIF(euclid_dist_m, 0.0), 2) AS circ, COUNT(*) OVER () "
            f"FROM tmp_all_candidate_edges_res11 "
            f"WHERE is_accepted AND ((mode != 'auto' AND euclid_dist_m >= {circ_min_soft}) OR (mode = 'auto' AND euclid_dist_m >= {circ_min_auto})) "
            f"AND (network_dist_m / NULLIF(euclid_dist_m, 0.0)) > {ext_circ} ORDER BY circ DESC, origin_res11 ASC, target_res11 ASC LIMIT 5"
        ).fetchall()
        if c_rows:
            wave_state["circ_tot"] = int(wave_state["circ_tot"]) + int(c_rows[0][4])
            circ_top5.extend((int(r[0]), int(r[1]), str(r[2]), float(r[3])) for r in c_rows)
            circ_top5.sort(key=lambda item: (-item[3], item[0], item[1]))
            del circ_top5[5:]

        q_qt = (
            "SELECT DISTINCT target_res11 FROM tmp_sparse_block_tgts_flat "
            "WHERE target_res11 IN (SELECT target_res11 FROM tmp_all_candidate_edges_res11 WHERE slug_rk <= max_knn_quota) "
            "UNION SELECT DISTINCT target_res11 FROM tmp_shortcircuit_d0_edges_res11"
        )
        queried_tgts.update(int(r[0]) for r in self.conn.execute(q_qt).fetchall() if r[0] is not None)
        accepted_tgts.update(int(r[0]) for r in self.conn.execute(f"SELECT DISTINCT target_res11 FROM {out_wave_table}").fetchall() if r[0] is not None)

        q_knn = (
            "WITH acc AS (SELECT DISTINCT o.block_res8, e.target_res11 FROM tmp_all_candidate_edges_res11 e "
            "JOIN tmp_sparse_origins o ON e.origin_res11 = o.origin_res11 WHERE e.is_accepted), "
            "slots AS (SELECT c.block_res8, c.quota_group_slug, COUNT(DISTINCT c.target_res11) AS avail_a, "
            "MAX(c.knn_quota) AS knn_q, COUNT(DISTINCT a.target_res11) AS acc_a FROM tmp_sparse_blk_knn_cands c "
            "JOIN tmp_sparse_block_tgts_flat f ON c.block_res8 = f.block_res8 AND c.target_res11 = f.target_res11 "
            "AND ((c.elig_walk AND f.elig_walk) OR (c.elig_bike AND f.elig_bike) OR (c.elig_auto AND f.elig_auto)) "
            "LEFT JOIN acc a ON c.block_res8 = a.block_res8 AND c.target_res11 = a.target_res11 GROUP BY 1, 2) "
            "SELECT NULL::VARCHAR AS grp, COUNT(*)::BIGINT AS c1, COUNT(*) FILTER (WHERE acc_a < LEAST(avail_a, knn_q))::BIGINT AS c2 FROM slots "
            "UNION ALL SELECT quota_group_slug::VARCHAR AS grp, COUNT(*)::BIGINT AS c1, 0::BIGINT AS c2 FROM slots WHERE acc_a < LEAST(avail_a, knn_q) GROUP BY 1"
        )
        for grp, c1, c2 in self.conn.execute(q_knn).fetchall():
            if grp is None:
                wave_state["tot_slots"] = int(wave_state["tot_slots"]) + int(c1)
                wave_state["under_slots"] = int(wave_state["under_slots"]) + int(c2)
            else:
                under_by_grp[str(grp)] = under_by_grp.get(str(grp), 0) + int(c1)

        q_seg = (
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
            "SELECT 'RAW' AS kind, block_res8, seg, target_res11 FROM raw_t UNION ALL SELECT 'DEDUP' AS kind, block_res8, seg, target_res11 FROM knn_g"
        )
        self.conn.execute(q_seg)
        ddl = "INSERT INTO tmp_35_acc_blk_impact" if blk_init else "CREATE OR REPLACE TEMP TABLE tmp_35_acc_blk_impact AS"
        q_acc_blk = (
            f"{ddl} WITH blks AS (SELECT DISTINCT block_res8 FROM tmp_sparse_origins) SELECT b.block_res8, "
            "COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW' AND s.seg = 'LEVEL_0_EDU_5_GROUPS')::BIGINT AS raw_0e, "
            "COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP' AND s.seg = 'LEVEL_0_EDU_5_GROUPS')::BIGINT AS ded_0e, "
            "COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW' AND s.seg = 'LEVEL_0_HEALTH_TRANSIT_ROAD')::BIGINT AS raw_0h, "
            "COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP' AND s.seg = 'LEVEL_0_HEALTH_TRANSIT_ROAD')::BIGINT AS ded_0h, "
            "COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW' AND s.seg = 'LEVEL_1_NMS_RES11')::BIGINT AS raw_1, "
            "COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP' AND s.seg = 'LEVEL_1_NMS_RES11')::BIGINT AS ded_1, "
            "COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW' AND s.seg = 'LEVEL_2_NMS_RES10')::BIGINT AS raw_2, "
            "COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP' AND s.seg = 'LEVEL_2_NMS_RES10')::BIGINT AS ded_2, "
            "COUNT(s.target_res11) FILTER (WHERE s.kind = 'RAW')::BIGINT AS raw_all, "
            "COUNT(DISTINCT s.target_res11) FILTER (WHERE s.kind = 'DEDUP')::BIGINT AS ded_all "
            "FROM blks b LEFT JOIN tmp_35_blk_seg_knn s ON b.block_res8 = s.block_res8 GROUP BY 1"
        )
        self.conn.execute(q_acc_blk)
        wave_state["blk_init"] = True
        self.conn.execute("DROP TABLE IF EXISTS tmp_35_blk_seg_knn")

    def generate_valhalla_sparse_audit_report(
        self: Any, out_dir: Path, out_sparse_table: str, wave_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_valhalla_sparse_efficiency.parquet and writes 01_report_valhalla_sparse_and_shortcircuits.txt."""
        if wave_state is None:
            wave_state = {}
            self.accumulate_wave_sparse_audit(wave_state, out_sparse_table)
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_valhalla_sparse_efficiency.parquet", reports_dir / "01_report_valhalla_sparse_and_shortcircuits.txt"
        warn_pct = float(self.config["route_valhalla_sparse_res11.post_valhalla_reject_warn_pct"])
        ext_circ = float(self.config["route_valhalla_sparse_res11.extreme_circuity_threshold"])

        mode_agg: Dict[str, List[int]] = wave_state.get("mode_agg", {})
        modes_sorted = sorted(mode_agg.keys())
        m_tbl = pa.table({
            "mode": pa.array(modes_sorted, type=pa.string()),
            "total_candidate_pairs": pa.array([mode_agg[m][0] for m in modes_sorted], type=pa.int64()),
            "short_circuited_d0_pairs": pa.array([mode_agg[m][1] for m in modes_sorted], type=pa.int64()),
            "short_circuited_d0_pct": pa.array([round((mode_agg[m][1] * 100.0 / mode_agg[m][0]) if mode_agg[m][0] else 0.0, 2) for m in modes_sorted], type=pa.float64()),
            "valhalla_http_pairs": pa.array([mode_agg[m][2] for m in modes_sorted], type=pa.int64()),
            "accepted_within_max_s_pairs": pa.array([mode_agg[m][3] for m in modes_sorted], type=pa.int64()),
            "post_valhalla_rejected_pct": pa.array([round((mode_agg[m][4] * 100.0 / mode_agg[m][2]) if mode_agg[m][2] else 0.0, 2) for m in modes_sorted], type=pa.float64()),
        })
        self.conn.register("v_35_audit_mode_eff", m_tbl)
        try:
            pq_rows = self.export_audit_parquet("SELECT * FROM v_35_audit_mode_eff ORDER BY mode ASC", audit_pq)
        finally:
            self.conn.unregister("v_35_audit_mode_eff")
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}%", f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.2f}%")
            for r in pq_rows
        ]
        slug_agg: Dict[Tuple[str, str], List[int]] = wave_state.get("slug_agg", {})
        warn_list = sorted(
            [(slug, m, v[0], v[1], round((v[1] * 100.0 / v[0]) if v[0] else 0.0, 2)) for (slug, m), v in slug_agg.items() if round((v[1] * 100.0 / v[0]) if v[0] else 0.0, 2) > warn_pct],
            key=lambda item: (-item[4], item[0]),
        )
        t2_rows: List[Tuple[str, ...]] = [(r[0], r[1], f"{r[2]:,}", f"{r[3]:,}", f"{r[4]:.2f}%") for r in warn_list[:15]] or [("NONE", "-", "0", "0", "0.00%")]
        circ_tot = int(wave_state.get("circ_tot", 0))
        circ_top5: List[Tuple[int, int, str, float]] = wave_state.get("circ_top5", [])
        circ_str = "; ".join(f"{r[0]}->{r[1]}[{r[2]}]={r[3]:.2f}x" for r in circ_top5) if circ_top5 else "NONE"

        self.conn.register("v_35_q_tgts", pa.table({"target_res11": pa.array(sorted(wave_state.get("queried_tgts", set())), type=pa.int64())}))
        try:
            self.conn.register("v_35_a_tgts", pa.table({"target_res11": pa.array(sorted(wave_state.get("accepted_tgts", set())), type=pa.int64())}))
            try:
                island_rows = self.conn.execute(
                    "SELECT t.target_res11, t.primary_slug, COUNT(*) OVER ()::BIGINT FROM tmp_unique_target_anchors_res11 t "
                    "JOIN v_35_q_tgts q ON t.target_res11 = q.target_res11 LEFT JOIN v_35_a_tgts e ON t.target_res11 = e.target_res11 "
                    "WHERE e.target_res11 IS NULL ORDER BY t.target_res11 ASC LIMIT 5"
                ).fetchall()
                pruned_row = self.conn.execute(
                    "SELECT COUNT(*) FROM tmp_unique_target_anchors_res11 t LEFT JOIN v_35_a_tgts e ON t.target_res11 = e.target_res11 WHERE e.target_res11 IS NULL"
                ).fetchone() or (0,)
            finally:
                self.conn.unregister("v_35_a_tgts")
        finally:
            self.conn.unregister("v_35_q_tgts")
        unreachable_queried_cnt = int(island_rows[0][2]) if island_rows else 0
        knn_cluster_pruned_cnt = max(0, int(pruned_row[0]) - unreachable_queried_cnt)
        island_str = "; ".join(f"{r[0]}[{r[1]}]" for r in island_rows) if island_rows else "NONE"
        tot_slots, under_slots = int(wave_state.get("tot_slots", 0)), int(wave_state.get("under_slots", 0))
        under_by_grp: Dict[str, int] = wave_state.get("under_by_grp", {})
        top5_items = sorted(under_by_grp.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        top5_under = ", ".join(f"{k}:{v}" for k, v in top5_items) if top5_items else "none"
        t3_rows: List[Tuple[str, ...]] = [
            ("PROBE_EXTREME_CIRCUITY_AND_ISLANDS", f"extreme_circuity_cnt(>={ext_circ:.1f}x)={circ_tot:,} | extreme_circuity_top5={circ_str} | unreachable_queried_targets={unreachable_queried_cnt} ({island_str}) | knn_cluster_pruned_anchors={knn_cluster_pruned_cnt}", "OK" if unreachable_queried_cnt == 0 else "WARN"),
            ("PROBE_KNN_QUOTA_FULFILLMENT", f"evaluated_slots={tot_slots:,} | under_quota_slots={under_slots:,} | top5_under=({top5_under}) ([REG-VAL-07] accepted < LEAST(available_anchors, knn_quota))", "OK" if under_slots == 0 else "WARN"),
        ]
        t4_rows = self._build_cross_matrix_35_rows()
        sum_tot, sum_d0 = sum(v[0] for v in mode_agg.values()), sum(v[1] for v in mode_agg.values())
        d0_pct = round((sum_d0 * 100.0 / sum_tot) if sum_tot else 0.0, 2)
        reqs_cnt, http_sec = int(self._last_valhalla_reqs_cnt), float(self._last_valhalla_http_sec)
        t5_rows: List[Tuple[str, ...]] = []
        for seg_lbl, rc, dc in (("LEVEL_0_EDU_5_GROUPS", "raw_0e", "ded_0e"), ("LEVEL_0_HEALTH_TRANSIT_ROAD", "raw_0h", "ded_0h"), ("LEVEL_1_NMS_RES11", "raw_1", "ded_1"), ("LEVEL_2_NMS_RES10", "raw_2", "ded_2"), ("ALL_SPARSE_STRATA_TOTAL", "raw_all", "ded_all")):
            sr = self.conn.execute(
                f"SELECT COUNT(*), ROUND(COALESCE(AVG({rc}), 0.0), 2), ROUND(COALESCE(AVG({dc}), 0.0), 2), "
                f"COALESCE(MIN({dc}), 0), COALESCE(CAST(ROUND(QUANTILE_CONT({dc}, 0.50)) AS INTEGER), 0), "
                f"COALESCE(CAST(ROUND(QUANTILE_CONT({dc}, 0.90)) AS INTEGER), 0), COALESCE(MAX({dc}), 0) FROM tmp_35_acc_blk_impact"
            ).fetchone() if wave_state.get("blk_init") else None
            b_cnt = int(sr[0]) if sr else 0
            m_raw, m_ded = (float(sr[1]), float(sr[2])) if sr else (0.0, 0.0)
            mn_a, p50_a, p90_a, mx_a = (int(sr[3]), int(sr[4]), int(sr[5]), int(sr[6])) if sr else (0, 0, 0, 0)
            http_str = f"{reqs_cnt:,} reqs / {http_sec:.2f}s" if seg_lbl == "ALL_SPARSE_STRATA_TOTAL" else "-"
            t5_rows.append((seg_lbl, f"{b_cnt:,}", f"{m_raw:.2f}", f"{m_ded:.2f}", f"{mn_a}", f"{p50_a}", f"{p90_a}", f"{mx_a}", f"{d0_pct:.2f}%", http_str))

        t1_str = format_ascii_table(("Mode", "Total_Candidate_Pairs", "ShortCircuited_d0_Pairs", "ShortCircuited_d0_Pct", "Valhalla_HTTP_Pairs", "Accepted_Within_MaxS_Pairs", "Post_Valhalla_Rejected_Pct"), t1_rows or [("-", "0", "0", "0.00%", "0", "0", "0.00%")])
        t2_str = format_ascii_table(("Tuple_Slug", "Mode", "Valhalla_HTTP_Pairs", "Rejected_Pairs", "Post_Valhalla_Rejected_Pct"), t2_rows)
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        t4_str = format_ascii_table(("Level_ID", "Routing_Stratum", "Quota_Group_Slug", "Cfg_Tuples", "Qual_Entities", "Pre_Mut_Pairs", "Post_Mut_Anchors", "Intra_Cell_Gain_Pct", "Quota_Before_Sum", "Quota_After_Grp"), t4_rows)
        t5_str = format_ascii_table(("Level_Segment", "Blocks_Res8", "Mean_Raw_Cands", "Mean_Dedup_Anchors", "Min_Anchors", "P50_Anchors", "P90_Anchors", "Max_Anchors", "ShortCircuit_d0_Pct", "Valhalla_HTTP_Reqs_Sec"), t5_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125, "REPORT 01 — STAGE 35: SPARSE H3 RES 11 VALHALLA MATRIX ROUTING, D=0 SHORT-CIRCUITS & MODAL PRUNING AUDIT", "=" * 125, "",
                "--- TABLE 1: SPARSE VALHALLA MATRIX EFFICIENCY & D=0 SHORT-CIRCUIT KPI BY MODE ---", t1_str, "",
                f"--- TABLE 2: TUPLES EXCEEDING POST-VALHALLA REJECTION THRESHOLD (> {warn_pct:.1f}%) ---", t2_str, "",
                "--- TABLE 3: EXTREME CIRCUITY & UNREACHABLE ISLANDS DIAGNOSTIC PROBE (PROBE_EXTREME_CIRCUITY_AND_ISLANDS) ---", t3_str, "",
                "--- TABLE 4: CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS (UNIFIED TARGETS 31..34) ---", t4_str, "",
                "--- TABLE 5: VALHALLA_TARGETS_IMPACT_PER_BLOCK_RES8 ---", t5_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
