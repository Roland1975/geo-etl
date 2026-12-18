# core/mixins/backprop_tt_edges_res12/mixin_backprop_res12_audit.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class BackpropRes12AuditMixin:
    """
    [REG-VAL-05], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_backprop_res12.parquet + 01_report_backprop_res12_and_modes.txt in O(1) RAM.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    presorted_chunks_dir: Optional[Path]

    def get_routing_tuples_37_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_37 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "backprop_tt_edges_res12.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_37"
        )

    @staticmethod
    def _compute_exact_hist_quantiles(
        hist: List[Tuple[int, int]],
    ) -> Tuple[int, float, float, float, float, float, int]:
        """2. Computes exact R-7 continuous quantiles from a sorted discrete histogram."""
        if not hist:
            return (0, 0.0, 0.0, 0.0, 0.0, 0.0, 0)
        total = sum(c for _, c in hist)
        if total <= 0:
            return (0, 0.0, 0.0, 0.0, 0.0, 0.0, 0)
        specs: List[Tuple[int, int, float]] = []
        needed_set = set()
        for p in (0.10, 0.25, 0.50, 0.75, 0.90):
            pos = p * (total - 1)
            lo = int(pos)
            hi = lo if pos == lo else lo + 1
            specs.append((lo, hi, pos - lo))
            needed_set.add(lo)
            needed_set.add(hi)
        needed = sorted(needed_set)
        val_at: Dict[int, int] = {}
        cum, n_idx, n_len = 0, 0, len(needed)
        for tt_val, cnt in hist:
            cum += cnt
            while n_idx < n_len and needed[n_idx] < cum:
                val_at[needed[n_idx]] = tt_val
                n_idx += 1
            if n_idx >= n_len:
                break
        qs = [val_at[lo] + frac * (val_at[hi] - val_at[lo]) for lo, hi, frac in specs]
        return (hist[0][0], qs[0], qs[1], qs[2], qs[3], qs[4], hist[-1][0])

    def _audit_presorted_chunks(
        self: Any, chunk_files: List[Path], origin_map_expr: Optional[str]
    ) -> Tuple[Dict[str, List[Tuple[int, int]]], int, int, Dict[str, int], Optional[int], Dict[str, int], Dict[str, int], int]:
        """3. Single-pass presorted chunk audit: histogram, unique targets/origins, OOM & intra+boundary duplicates."""
        prev_row = self.conn.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
        prev_preserve = str(prev_row[0]).lower() == "true" if prev_row else False
        hist_acc: Dict[str, Dict[int, int]] = {}
        uniq_orig_map: Dict[str, int] = {}
        oom_orig_map: Dict[str, int] = {}
        canonical_orig: Optional[int] = None
        dup_cnt, prev_last_key = 0, None
        try:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_bp_seen_tgts (mode VARCHAR, target_res12 BIGINT)")
            if origin_map_expr:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_bp_canon_r12 AS SELECT DISTINCT h3_res12::BIGINT AS h3_res12 "
                    f"FROM {origin_map_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 ORDER BY 1 ASC"
                )
                c_row = self.conn.execute("SELECT COUNT(*)::BIGINT FROM tmp_bp_canon_r12").fetchone()
                canonical_orig = int(c_row[0]) if c_row else 0
            for cf in chunk_files:
                self.conn.execute("PRAGMA preserve_insertion_order=true")
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_bp_chk AS SELECT origin_res12::BIGINT AS origin_res12, "
                    f"target_res12::BIGINT AS target_res12, mode::VARCHAR AS mode, "
                    f"travel_time_sec::INTEGER AS travel_time_sec FROM read_parquet('{cf.as_posix()}')"
                )
                b_row = self.conn.execute(
                    "SELECT COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE p_o = origin_res12 AND p_t = target_res12 AND p_m = mode)::BIGINT, "
                    "FIRST(origin_res12), FIRST(target_res12), FIRST(mode), LAST(origin_res12), LAST(target_res12), LAST(mode) "
                    "FROM (SELECT origin_res12, target_res12, mode, LAG(origin_res12) OVER () AS p_o, "
                    "LAG(target_res12) OVER () AS p_t, LAG(mode) OVER () AS p_m FROM tmp_bp_chk)"
                ).fetchone()
                if b_row is not None and int(b_row[0]) > 0:
                    cur_first = (int(b_row[2]), int(b_row[3]), str(b_row[4]))
                    dup_cnt += int(b_row[1]) + (1 if prev_last_key == cur_first else 0)
                    prev_last_key = (int(b_row[5]), int(b_row[6]), str(b_row[7]))
                    self.conn.execute("PRAGMA preserve_insertion_order=false")
                    for m_raw, tt_raw, c_raw in self.conn.execute(
                        "SELECT mode, travel_time_sec, COUNT(*)::BIGINT FROM tmp_bp_chk GROUP BY 1, 2"
                    ).fetchall():
                        m_hist = hist_acc.setdefault(str(m_raw), {})
                        tt_i = int(tt_raw)
                        m_hist[tt_i] = (m_hist[tt_i] if tt_i in m_hist else 0) + int(c_raw)
                    self.conn.execute("INSERT INTO tmp_bp_seen_tgts SELECT DISTINCT mode, target_res12 FROM tmp_bp_chk")
                    if origin_map_expr:
                        q_om = (
                            "WITH chunk_om AS (SELECT DISTINCT origin_res12, mode FROM tmp_bp_chk), "
                            "canon AS (SELECT h3_res12 FROM tmp_bp_canon_r12 WHERE h3_res12 BETWEEN "
                            "(SELECT MIN(origin_res12) FROM chunk_om) AND (SELECT MAX(origin_res12) FROM chunk_om)) "
                            "SELECT c.mode, COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE k.h3_res12 IS NULL)::BIGINT "
                            "FROM chunk_om c LEFT JOIN canon k ON c.origin_res12 = k.h3_res12 GROUP BY 1"
                        )
                        for m_raw, c_raw, oom_raw in self.conn.execute(q_om).fetchall():
                            ms = str(m_raw)
                            uniq_orig_map[ms] = (uniq_orig_map[ms] if ms in uniq_orig_map else 0) + int(c_raw)
                            oom_orig_map[ms] = (oom_orig_map[ms] if ms in oom_orig_map else 0) + int(oom_raw)
                    else:
                        for m_raw, c_raw in self.conn.execute("SELECT mode, COUNT(DISTINCT origin_res12)::BIGINT FROM tmp_bp_chk GROUP BY 1").fetchall():
                            ms = str(m_raw)
                            uniq_orig_map[ms] = (uniq_orig_map[ms] if ms in uniq_orig_map else 0) + int(c_raw)
                self.conn.execute("DROP TABLE IF EXISTS tmp_bp_chk")
            uniq_tgt_map: Dict[str, int] = {
                str(r[0]): int(r[1])
                for r in self.conn.execute("SELECT mode, COUNT(DISTINCT target_res12)::BIGINT FROM tmp_bp_seen_tgts GROUP BY 1").fetchall()
            }
        finally:
            self.conn.execute("DROP TABLE IF EXISTS tmp_bp_chk; DROP TABLE IF EXISTS tmp_bp_seen_tgts; DROP TABLE IF EXISTS tmp_bp_canon_r12")
            self.conn.execute(f"PRAGMA preserve_insertion_order={'true' if prev_preserve else 'false'}")
        hist_by_mode: Dict[str, List[Tuple[int, int]]] = {ms: sorted(mh.items()) for ms, mh in hist_acc.items()}
        tot_cnt = sum(c for sh in hist_by_mode.values() for _, c in sh)
        neg_cnt = sum(c for sh in hist_by_mode.values() for tt_i, c in sh if tt_i < 0)
        return hist_by_mode, tot_cnt, neg_cnt, uniq_tgt_map, canonical_orig, uniq_orig_map, oom_orig_map, dup_cnt

    def generate_backprop_res12_audit_report(
        self: Any, out_dir: Path, out_edges_table: str, origin_map_expr: Optional[str] = None
    ) -> Tuple[Path, Path]:
        """4. Materializes audit_backprop_res12.parquet and writes 01_report_backprop_res12_and_modes.txt in O(1) RAM."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_backprop_res12.parquet", reports_dir / "01_report_backprop_res12_and_modes.txt"

        r11_map: Dict[str, int] = (
            {str(r[0]): int(r[1]) for r in self.conn.execute("SELECT mode::VARCHAR, edges_res11::BIGINT FROM tmp_bp_r11_mode_counts").fetchall()}
            if self.get_relation_columns("tmp_bp_r11_mode_counts") else {}
        )
        ped_r11: Optional[int] = r11_map["pedestrian"] if "pedestrian" in r11_map else None
        chunks_dir: Optional[Path] = getattr(self, "presorted_chunks_dir", None)
        chunk_files = sorted(chunks_dir.glob("*.parquet")) if chunks_dir is not None else []
        if chunk_files:
            hist_by_mode, tot_cnt, neg_cnt, uniq_tgt_map, canonical_orig, uniq_orig_map, oom_orig_map, dup_cnt = self._audit_presorted_chunks(chunk_files, origin_map_expr)
        else:
            hist_rows = self.conn.execute(f"SELECT mode::VARCHAR, travel_time_sec::INTEGER, COUNT(*)::BIGINT FROM {out_edges_table} GROUP BY 1, 2 ORDER BY 1 ASC, 2 ASC").fetchall()
            hist_by_mode, tot_cnt, neg_cnt = {}, 0, 0
            for m_raw, tt_raw, c_raw in hist_rows:
                m_s, tt_i, c_i = str(m_raw), int(tt_raw), int(c_raw)
                hist_by_mode.setdefault(m_s, []).append((tt_i, c_i))
                tot_cnt += c_i
                neg_cnt += c_i if tt_i < 0 else 0
            uniq_tgt_map = {str(r[0]): int(r[1]) for r in self.conn.execute(f"SELECT mode::VARCHAR, COUNT(DISTINCT target_res12)::BIGINT FROM {out_edges_table} GROUP BY 1").fetchall()}
            canonical_orig, uniq_orig_map, oom_orig_map = None, {}, {}
            if origin_map_expr:
                c_row = self.conn.execute(f"SELECT COUNT(DISTINCT h3_res12)::BIGINT FROM {origin_map_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0").fetchone()
                canonical_orig = int(c_row[0]) if c_row else 0
                q_mem = (
                    f"WITH chunk_om AS (SELECT DISTINCT origin_res12::BIGINT AS origin_res12, mode::VARCHAR AS mode FROM {out_edges_table}), "
                    f"canon AS (SELECT DISTINCT h3_res12::BIGINT AS h3_res12 FROM {origin_map_expr} WHERE h3_res12 IS NOT NULL AND h3_res12 > 0) "
                    f"SELECT c.mode, COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE k.h3_res12 IS NULL)::BIGINT "
                    f"FROM chunk_om c LEFT JOIN canon k ON c.origin_res12 = k.h3_res12 GROUP BY 1"
                )
                for m_raw, c_raw, oom_raw in self.conn.execute(q_mem).fetchall():
                    uniq_orig_map[str(m_raw)], oom_orig_map[str(m_raw)] = int(c_raw), int(oom_raw)
            else:
                for m_raw, c_raw in self.conn.execute(f"SELECT mode::VARCHAR, COUNT(DISTINCT origin_res12)::BIGINT FROM {out_edges_table} GROUP BY 1").fetchall():
                    uniq_orig_map[str(m_raw)] = int(c_raw)
            prev_row = self.conn.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
            prev_preserve = str(prev_row[0]).lower() == "true" if prev_row else False
            self.conn.execute("PRAGMA preserve_insertion_order=true")
            try:
                dup_row = self.conn.execute(
                    f"SELECT COUNT(*)::BIGINT FROM (SELECT origin_res12, target_res12, mode, "
                    f"LAG(origin_res12) OVER () AS p_o, LAG(target_res12) OVER () AS p_t, LAG(mode) OVER () AS p_m "
                    f"FROM {out_edges_table}) WHERE p_o = origin_res12 AND p_t = target_res12 AND p_m = mode"
                ).fetchone() or (0,)
            finally:
                self.conn.execute(f"PRAGMA preserve_insertion_order={'true' if prev_preserve else 'false'}")
            dup_cnt = int(dup_row[0])

        val_tuples: List[str] = []
        for m in sorted(hist_by_mode.keys()):
            hist = hist_by_mode[m]
            e12 = sum(c for _, c in hist)
            r11_e = r11_map[m] if m in r11_map else (ped_r11 if ped_r11 is not None else 0)
            amp_den = r11_map[m] if m in r11_map else (ped_r11 if ped_r11 is not None else 1)
            uo = uniq_orig_map[m] if m in uniq_orig_map else 0
            ut = uniq_tgt_map[m] if m in uniq_tgt_map else 0
            min_v, q10, q25, q50, q75, q90, max_v = self._compute_exact_hist_quantiles(hist)
            m_esc = m.replace("'", "''")
            val_tuples.append(
                f"('{m_esc}'::VARCHAR, {r11_e}::BIGINT, {e12}::BIGINT, "
                f"ROUND({e12} * 1.0 / NULLIF({amp_den}, 0), 2)::DOUBLE, {uo}::BIGINT, {ut}::BIGINT, "
                f"{min_v}::INTEGER, ROUND({q10!r}::DOUBLE, 1)::DOUBLE, ROUND({q25!r}::DOUBLE, 1)::DOUBLE, "
                f"ROUND({q50!r}::DOUBLE, 1)::DOUBLE, ROUND({q75!r}::DOUBLE, 1)::DOUBLE, "
                f"ROUND({q90!r}::DOUBLE, 1)::DOUBLE, {max_v}::INTEGER)"
            )
        if val_tuples:
            cols = (
                "mode, edges_res11, edges_res12, amp_factor_x, uniq_origins_res12, uniq_targets_res12, "
                "min_tt_s, p10_tt_s, p25_tt_s, p50_tt_s, p75_tt_s, p90_tt_s, max_tt_s"
            )
            q_audit = f"SELECT * FROM (VALUES {', '.join(val_tuples)}) AS t({cols}) ORDER BY mode ASC"
        else:
            q_audit = (
                "SELECT ''::VARCHAR AS mode, 0::BIGINT AS edges_res11, 0::BIGINT AS edges_res12, "
                "0.0::DOUBLE AS amp_factor_x, 0::BIGINT AS uniq_origins_res12, 0::BIGINT AS uniq_targets_res12, "
                "0::INTEGER AS min_tt_s, 0.0::DOUBLE AS p10_tt_s, 0.0::DOUBLE AS p25_tt_s, 0.0::DOUBLE AS p50_tt_s, "
                "0.0::DOUBLE AS p75_tt_s, 0.0::DOUBLE AS p90_tt_s, 0::INTEGER AS max_tt_s WHERE 1=0"
            )
        pq_rows = self.export_audit_parquet(q_audit, audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}x",
                f"{int(r[4]):,}", f"{int(r[5]):,}", f"{int(r[6])}s", f"{float(r[7]):.1f}s",
                f"{float(r[8]):.1f}s", f"{float(r[9]):.1f}s", f"{float(r[10]):.1f}s", f"{float(r[11]):.1f}s", f"{int(r[12])}s",
            )
            for r in pq_rows
        ]

        dup_pct = (dup_cnt * 100.0 / tot_cnt) if tot_cnt > 0 else 0.0
        mono_viol = sum(
            1 for r in pq_rows
            if not (0.0 <= float(r[6]) <= float(r[7]) <= float(r[8]) <= float(r[9]) <= float(r[10]) <= float(r[11]) <= float(r[12]))
        )
        max_orig = max((int(r[4]) for r in pq_rows), default=0)
        ref_orig = canonical_orig if canonical_orig is not None else max_orig
        miss_by_mode = {str(r[0]): max(0, ref_orig - int(r[4])) for r in pq_rows}
        oom_by_mode = {
            str(r[0]): max(oom_orig_map[str(r[0])] if str(r[0]) in oom_orig_map else 0, max(0, int(r[4]) - ref_orig))
            for r in pq_rows
        }
        max_miss = max(miss_by_mode.values(), default=0)
        total_oom = sum(oom_by_mode.values())
        miss_str = ", ".join(f"{m}:{d}" for m, d in miss_by_mode.items() if d > 0) or "none"
        oom_str = ", ".join(f"{m}:+{d}" for m, d in oom_by_mode.items() if d > 0) or "none"
        cov_status = (
            "FAIL"
            if (neg_cnt > 0 or mono_viol > 0 or total_oom > 0)
            else ("WARN" if (ref_orig > 100 and max_miss > 0) else "OK")
        )
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_DUPLICATE_RES12_EDGES",
                f"duplicate_edges={dup_cnt} / total_edges={tot_cnt:,} ({dup_pct:.2f}% duplicates on (origin_res12, target_res12, mode))",
                "OK" if dup_cnt == 0 else "FAIL",
            ),
            (
                "PROBE_RES12_ORIGIN_COVERAGE_AND_TT_ORDER",
                f"neg_tt_cnt={neg_cnt} | quantile_order_violations={mono_viol} (0 <= min <= p10 <= p25 <= p50 <= p75 <= p90 <= max) | canonical_origins_res12={ref_orig:,} | max_origins_res12={max_orig:,} | out_of_map_origins_by_mode=({oom_str}) | missing_origins_by_mode=({miss_str})",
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
