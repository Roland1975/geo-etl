# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import numpy as np
import pyarrow as pa

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_stats import format_ascii_table

_WIDE12_SQL_DIR = Path("core/sql/build_wide_feature_table_res12")
_COV_BATCH_SIZE = 50
_ISO_CNT_RE = re.compile(r"^(.+)_(\d+)m_(pedestrian|bicycle|transit|auto)_count$")
_BASE_CNT_COLS = frozenset({
    "h3_res12", "h3_res11", "h3_res9", "h3_res8", "div_hash_id",
    "total_local_buildings_count", "total_local_house_numbers_count",
    "total_local_bosa_units_count", "total_local_addresses_count", "total_local_pois_count",
})


class WideRes12TuplesMixin:
    """
    [REG-WIDE-01], [REG-WIDE-02], [REG-VAL-08], [GLOBAL-ARC-31], [GLOBAL-ARC-43] & [GLOBAL-ARC-45] Loads
    wide_isochrone_tuples_cfg.csv & routing_tuples_cfg.csv, enforces cross-CSV routing_stratum sync, and emits audit report.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_wide_isochrone_tuples_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads wide_isochrone_tuples_cfg.csv + routing_tuples_cfg.csv and validates cross-CSV routing_stratum [REG-VAL-08]."""
        wide_cfg = self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_isochrone_tuples_52")
        rt_cfg = self.load_cfg_csv_to_temp_table("backprop_tt_edges_res12.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_52")
        self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene_52")
        macro_cfg = self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.macro_feature_groups_cfg_csv", "tmp_cfg_macro_feature_groups_52")
        c_cols = ("walk_contours_min_m", "bike_contours_min_m", "tc_contours_min_m", "auto_contours_min_m")
        for mg_name, mg_row in macro_cfg.items():
            if mg_row["enabled"].strip().lower() not in ("true", "false") or any(not mg_row[k].strip() or mg_row[k].strip().upper() == "OFF" for k in c_cols):
                raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid macro_feature_groups_cfg.csv row '{mg_name}' (empty or forbidden 'OFF', use 'NONE').")
        for slug, w_row in wide_cfg.items():
            if slug not in rt_cfg or w_row["routing_stratum"] != rt_cfg[slug]["routing_stratum"]:
                raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-30] Cross-CSV routing_stratum mismatch for '{slug}'.")
            if any(w_row[k].strip().upper() == "OFF" for k in c_cols):
                raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Forbidden 'OFF' contour sentinel for '{slug}' (use 'NONE').")
            mg_ref = w_row["macro_feature_group"].strip()
            if mg_ref != "NONE" and mg_ref not in macro_cfg:
                raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-30] Unknown macro_feature_group='{mg_ref}' for tuple '{slug}'.")
            if not w_row["secondary_cat"].strip() or w_row["dedup_rule_enum"].strip() not in ("DISTINCT_ENTITY_ID", "NONE"):
                raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid secondary_cat or dedup_rule_enum='{w_row['dedup_rule_enum']}' for '{slug}'.")
            if w_row["enabled"].lower() == "true" and w_row["emit_individual_iso_cols"].lower() == "true":
                rt_row = rt_cfg[slug]
                if rt_row["enabled"].lower() != "true" or int(rt_row["knn_quota"]) < 1:
                    raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-25] Tuple '{slug}' sets emit_individual_iso_cols=true in Stage 52 but has knn_quota=0 or enabled=false in routing_tuples_cfg.csv.")
        return wide_cfg

    def _prepare_tuples_and_spine(
        self: Any,
        magnet_index_expr: str,
        magnet_features_expr: str,
        origins_res11_expr: Optional[str] = None,
        targets_0d_expr: Optional[str] = None,
        targets_1d_expr: Optional[str] = None,
        targets_2d_s1_expr: Optional[str] = None,
        targets_2d_sn_expr: Optional[str] = None,
        elected_poles_expr: Optional[str] = None,
        origin_map_expr: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        1. Evaluates Res 9 footprint % across tuples and selects qualifying individual tuples + macro_feature_group rows.
        2. Builds the Z-Ordered H3 Res 12 spine table (strictly scoped to TOI origin_map_expr) and 1NF targets.
        """
        self.get_wide_isochrone_tuples_cfg()
        v = ParquetContractValidator(metric_crs=self.metric_crs)
        orig_s, omap_s, t0d_s, t1d_s, t2d_s1, t2d_sn, epoles_s = [
            self.ensure_relation_or_empty(expr, empty_name, contract)
            for expr, empty_name, contract in (
                (origins_res11_expr, "tmp_empty_52_orig", v.get_contract("ov_origins_res11")),
                (origin_map_expr, "tmp_empty_52_omap", v.get_contract("ov_origin_res12_to_res11_map")),
                (targets_0d_expr, "tmp_empty_52_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract()),
                (targets_1d_expr, "tmp_empty_52_t1d", v.get_contract("ov_targets_1d_line_res11")),
                (targets_2d_s1_expr, "tmp_empty_52_t2d_s1", v.get_contract("ov_targets_2d_single_street")),
                (targets_2d_sn_expr, "tmp_empty_52_t2d_sn", v.get_contract("ov_targets_2d_multi_street")),
                (elected_poles_expr, "tmp_empty_52_epoles", ParquetContractValidator.get_elected_nms_poles_res11_contract()),
            )
        ]
        tot_r9_row = self.conn.execute(
            f"SELECT CASE WHEN EXISTS (SELECT 1 FROM {omap_s}) THEN (SELECT COUNT(DISTINCT h3_res9) FROM {omap_s} WHERE h3_res9 > 0) "
            f"ELSE (SELECT COUNT(DISTINCT h3_res9) FROM {magnet_index_expr} WHERE h3_res9 > 0) END"
        ).fetchone()
        tot_res9 = int(tot_r9_row[0]) if (tot_r9_row and tot_r9_row[0]) else 0
        min_pct = float(self.config["build_wide_feature_table_res12.min_footprint_pct"])

        s1 = (_WIDE12_SQL_DIR / "01_selected_tuples_and_spine.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s1, tot_res9=max(1, tot_res9), magnet_features_expr=magnet_features_expr, magnet_index_expr=magnet_index_expr,
            origin_map_expr=omap_s, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s, targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, min_footprint_pct=min_pct,
        ))
        s2 = (_WIDE12_SQL_DIR / "02_reachable_counts.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s2, magnet_features_expr=magnet_features_expr, magnet_index_expr=magnet_index_expr, origins_res11_expr=orig_s,
            targets_0d_expr=t0d_s, targets_1d_expr=t1d_s, targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, elected_poles_expr=epoles_s,
        ))
        s4 = (_WIDE12_SQL_DIR / "04_prepare_res9_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s4, magnet_features_expr=magnet_features_expr, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s,
            targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, elected_poles_expr=epoles_s,
        ))
        q_meta = (
            "SELECT slug_idx, tuple_slug, feature_kind, emit_local_col, emit_individual_iso_cols, "
            "walk_contours_min_m, bike_contours_min_m, tc_contours_min_m, auto_contours_min_m "
            "FROM tmp_wide12_selected_tuples ORDER BY slug_idx ASC"
        )
        slug_meta_list: List[Dict[str, Any]] = [
            {
                "slug_idx": int(r[0]), "tuple_slug": str(r[1]), "feature_kind": str(r[2]),
                "emit_local_col": bool(r[3]), "emit_individual_iso_cols": bool(r[4]),
                "walk_contours_min_m": str(r[5]), "bike_contours_min_m": str(r[6]),
                "tc_contours_min_m": str(r[7]), "auto_contours_min_m": str(r[8]),
            }
            for r in self.conn.execute(q_meta).fetchall()
        ]
        r_cnt = self.conn.execute("SELECT COUNT(*) FROM tmp_wide12_spine").fetchone()
        return slug_meta_list, (int(r_cnt[0]) if r_cnt else 0)

    def _compute_local_tuple_matrix(
        self, start_idx: int, end_idx: int, r12_lo: int, r12_hi: int, num_slugs: int
    ) -> np.ndarray:
        """1. Aggregates distinct 1NF entity_idx per (local r12_idx, slug_idx) on slice [start_idx, end_idx]."""
        chunk_len = max(0, end_idx - start_idx + 1)
        local_mat = np.zeros((chunk_len, num_slugs), dtype=np.int32)
        if chunk_len == 0 or num_slugs == 0:
            return local_mat
        q_local = (
            f"SELECT (s.r12_idx - {start_idx})::INTEGER AS r12_idx, t.slug_idx::INTEGER AS slug_idx, "
            "COUNT(DISTINCT t.entity_idx)::INTEGER AS cnt "
            "FROM tmp_wide12_local_entities t JOIN tmp_wide12_spine s ON t.target_res12 = s.h3_res12 "
            f"WHERE s.r12_idx BETWEEN {start_idx} AND {end_idx} "
            f"AND t.target_res12 BETWEEN {r12_lo} AND {r12_hi} GROUP BY 1, 2"
        )
        local_pairs = self.conn.execute(q_local).fetchnumpy()
        if len(local_pairs["r12_idx"]) > 0:
            local_mat[local_pairs["r12_idx"], local_pairs["slug_idx"]] = local_pairs["cnt"]
        return local_mat

    def generate_wide_res12_audit_report(
        self: Any,
        out_dir: Path,
        out_count_table: str,
        slug_meta_list: Optional[List[Dict[str, Any]]] = None,
        iso_col_specs: Optional[List[Tuple[str, str, int, str]]] = None,
    ) -> Tuple[Path, Path]:
        """1. Materializes batched 50-col audit_wide_features_coverage.parquet and 01_report_wide_res12_monotonicity_and_coverage.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_wide_features_coverage.parquet"
        report_txt = reports_dir / "01_report_wide_res12_monotonicity_and_coverage.txt"

        if "tmp_cfg_wide_isochrone_tuples_52" not in self._csv_cfg_cache:
            self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_isochrone_tuples_52")
        if "tmp_cfg_macro_feature_groups_52" not in self._csv_cfg_cache:
            self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.macro_feature_groups_cfg_csv", "tmp_cfg_macro_feature_groups_52")
        macro_names = frozenset(self._csv_cfg_cache["tmp_cfg_macro_feature_groups_52"].keys())

        tot_r_row = self.conn.execute(f"SELECT COUNT(*) FROM {out_count_table}").fetchone()
        tot_rows = int(tot_r_row[0]) if tot_r_row else 0
        col_specs: List[Tuple[str, str, str, str, int]] = []
        eff_iso_specs: List[Tuple[str, str, int, str]] = []
        if slug_meta_list is None or iso_col_specs is None:
            for col in self.get_relation_columns(out_count_table):
                if col in _BASE_CNT_COLS:
                    continue
                m = _ISO_CNT_RE.match(col)
                if m:
                    s_name, c_min, m_name = m.group(1), int(m.group(2)), m.group(3)
                    f_kind = "MACRO_GROUP" if s_name in macro_names else "INDIVIDUAL_TUPLE"
                    eff_iso_specs.append((s_name, f_kind, c_min, m_name))
                    col_specs.append((col, s_name, f_kind, m_name, c_min))
                elif col.endswith("_local_count"):
                    s_name = col[:-12]
                    f_kind = "MACRO_GROUP" if s_name in macro_names else "INDIVIDUAL_TUPLE"
                    col_specs.append((col, s_name, f_kind, "local", 0))
        else:
            col_specs = [
                (f"{m['tuple_slug']}_local_count", m["tuple_slug"], m["feature_kind"], "local", 0)
                for m in slug_meta_list if m["emit_local_col"]
            ] + [
                (f"{s_name}_{c_min}m_{m_name}_count", s_name, f_kind, m_name, c_min)
                for s_name, f_kind, c_min, m_name in iso_col_specs
            ]
            eff_iso_specs = list(iso_col_specs)

        cov_c: List[str] = []
        cov_s: List[str] = []
        cov_fk: List[str] = []
        cov_m: List[str] = []
        cov_cm: List[int] = []
        cov_nz: List[int] = []
        cov_pct: List[float] = []
        cov_mx: List[int] = []
        for i in range(0, len(col_specs), _COV_BATCH_SIZE):
            batch = col_specs[i : i + _COV_BATCH_SIZE]
            b_sql = ", ".join(f"COUNT(*) FILTER (WHERE {c} > 0)::BIGINT, COALESCE(MAX({c}), 0)::INTEGER" for c, _, _, _, _ in batch)
            b_row = self.conn.execute(f"SELECT {b_sql} FROM {out_count_table}").fetchone()
            for j, (c_name, s_name, f_kind, m_name, c_min) in enumerate(batch):
                nz = int(b_row[2 * j]) if (b_row and b_row[2 * j] is not None) else 0
                mx = int(b_row[2 * j + 1]) if (b_row and b_row[2 * j + 1] is not None) else 0
                cov_c.append(c_name); cov_s.append(s_name); cov_fk.append(f_kind); cov_m.append(m_name)
                cov_cm.append(c_min); cov_nz.append(nz)
                cov_pct.append(round(nz * 100.0 / tot_rows, 2) if tot_rows > 0 else 0.0)
                cov_mx.append(mx)
        cov_tbl = pa.table({
            "col_name": pa.array(cov_c, type=pa.string()), "tuple_slug": pa.array(cov_s, type=pa.string()),
            "feature_kind": pa.array(cov_fk, type=pa.string()), "mode": pa.array(cov_m, type=pa.string()),
            "contour_min": pa.array(cov_cm, type=pa.int32()), "nonzero_rows": pa.array(cov_nz, type=pa.int64()),
            "nonzero_pct": pa.array(cov_pct, type=pa.float64()), "max_count": pa.array(cov_mx, type=pa.int32()),
        })
        self.conn.register("v_wide_cov_audit_rows", cov_tbl)
        try:
            self.export_audit_parquet("SELECT * FROM v_wide_cov_audit_rows", audit_pq, fetch_rows=False)
        finally:
            self.conn.unregister("v_wide_cov_audit_rows")

        grp_by_slug: Dict[str, Tuple[str, str]] = {
            str(r[0]): (str(r[1]), str(r[2]))
            for r in self.conn.execute("SELECT TRIM(tuple_slug), TRIM(routing_stratum), TRIM(macro_feature_group) FROM tmp_cfg_wide_isochrone_tuples_52").fetchall()
        }
        by_slug_mode: Dict[Tuple[str, str, str], List[int]] = {}
        for s_name, f_kind, c_min, m_name in eff_iso_specs:
            by_slug_mode.setdefault((s_name, f_kind, m_name), []).append(c_min)
        mono_checks: List[str] = []
        mono_by_grp: Dict[Tuple[str, str], List[str]] = {}
        sat_checks: List[Tuple[str, str]] = []
        for (s_name, f_kind, m_name), c_list in by_slug_mode.items():
            g_key = ("MACRO_GROUP_CONSOLIDATED", s_name) if f_kind == "MACRO_GROUP" else (grp_by_slug[s_name] if s_name in grp_by_slug else ("STRATUM_0_NON_ROUTED", "NONE"))
            sc = sorted(set(c_list))
            for i in range(len(sc) - 1):
                c_lo, c_hi = f"{s_name}_{sc[i]}m_{m_name}_count", f"{s_name}_{sc[i + 1]}m_{m_name}_count"
                cond = f"({c_lo} > {c_hi})"
                mono_checks.append(cond); mono_by_grp.setdefault(g_key, []).append(cond)
                sat_checks.append((c_hi, f"COUNT(*) FILTER (WHERE {c_hi} > 0 AND {c_lo} = {c_hi}) * 100.0 / NULLIF(COUNT(*), 0)"))
        mono_viol = 0
        grp_mono_cnts: Dict[Tuple[str, str], int] = {}
        if mono_checks and tot_rows > 0:
            g_keys = list(mono_by_grp.keys())
            m_exprs = [f"COUNT(*) FILTER (WHERE {' OR '.join(mono_checks)})"] + [f"COUNT(*) FILTER (WHERE {' OR '.join(mono_by_grp[k])})" for k in g_keys]
            r_m = self.conn.execute(f"SELECT {', '.join(m_exprs)} FROM {out_count_table}").fetchone()
            if r_m:
                mono_viol = int(r_m[0])
                grp_mono_cnts = {k: int(r_m[idx + 1]) for idx, k in enumerate(g_keys)}

        q_cross = (
            f"SELECT CASE WHEN a.feature_kind = 'MACRO_GROUP' THEN 'MACRO_GROUP_CONSOLIDATED' WHEN cfg.tuple_slug IS NULL THEN 'STRATUM_0_NON_ROUTED' ELSE TRIM(cfg.routing_stratum) END, "
            f"CASE WHEN a.feature_kind = 'MACRO_GROUP' THEN a.tuple_slug WHEN cfg.tuple_slug IS NULL THEN 'NONE' ELSE TRIM(cfg.macro_feature_group) END, "
            f"COUNT(DISTINCT a.tuple_slug), COUNT(*) FILTER (WHERE a.mode = 'local'), COUNT(*) FILTER (WHERE a.mode != 'local'), "
            f"ROUND(COALESCE(MEDIAN(a.nonzero_pct) FILTER (WHERE a.mode = 'pedestrian' AND a.contour_min = 10), 0.0), 2), "
            f"ROUND(COALESCE(MEDIAN(a.nonzero_pct) FILTER (WHERE a.mode = 'transit' AND a.contour_min = 15), 0.0), 2), "
            f"ROUND(COALESCE(MEDIAN(a.nonzero_pct) FILTER (WHERE a.mode = 'auto' AND a.contour_min = 15), 0.0), 2), COUNT(*) FILTER (WHERE a.nonzero_rows = 0) "
            f"FROM read_parquet('{audit_pq.as_posix()}') a LEFT JOIN tmp_cfg_wide_isochrone_tuples_52 cfg ON a.tuple_slug = TRIM(cfg.tuple_slug) GROUP BY 1, 2 ORDER BY 1 ASC, 2 ASC"
        )
        t_cross_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}", f"{int(r[4]):,}", f"{float(r[5]):.2f}%", f"{float(r[6]):.2f}%", f"{float(r[7]):.2f}%", f"{grp_mono_cnts[(str(r[0]), str(r[1]))] if (str(r[0]), str(r[1])) in grp_mono_cnts else 0}", f"{int(r[8]):,}")
            for r in self.conn.execute(q_cross).fetchall()
        ]
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{float(r[3]):.2f}%", f"{int(r[4]):,}", f"{int(r[5]):,}")
            for r in self.conn.execute(f"SELECT feature_kind, mode, COUNT(*), ROUND(AVG(nonzero_pct), 2), COUNT(*) FILTER (WHERE nonzero_rows = 0), MAX(max_count) FROM read_parquet('{audit_pq.as_posix()}') GROUP BY 1, 2 ORDER BY 1, 2").fetchall()
        ]
        t2_rows: List[Tuple[str, ...]] = [("PROBE_ISOCHRONE_MONOTONICITY", f"monotonicity_violations={mono_viol} across {len(mono_checks)} contour pairs and {tot_rows:,} magnets (count_c1 <= count_c2 <= count_c3)", "OK" if mono_viol == 0 else "FAIL")]
        p_cov = self.conn.execute(f"SELECT COUNT(*) FILTER (WHERE nonzero_rows = 0), COUNT(*) FILTER (WHERE {tot_rows} > 100 AND nonzero_rows = {tot_rows}) FROM read_parquet('{audit_pq.as_posix()}')").fetchone() or (0, 0)
        dead_cnt, bool_sat_cnt = int(p_cov[0]), int(p_cov[1])
        dead_cols = [str(r[0]) for r in self.conn.execute(f"SELECT col_name FROM read_parquet('{audit_pq.as_posix()}') WHERE nonzero_rows = 0 ORDER BY col_name LIMIT 3").fetchall()]
        bool_sat_cols = [str(r[0]) for r in self.conn.execute(f"SELECT col_name FROM read_parquet('{audit_pq.as_posix()}') WHERE {tot_rows} > 100 AND nonzero_rows = {tot_rows} ORDER BY col_name LIMIT 3").fetchall()] if bool_sat_cnt > 0 else []
        sat_cols: List[str] = []
        if sat_checks and tot_rows > 1:
            for i in range(0, len(sat_checks), _COV_BATCH_SIZE):
                sb = sat_checks[i : i + _COV_BATCH_SIZE]
                r_sat = self.conn.execute(f"SELECT {', '.join(e for _, e in sb)} FROM {out_count_table}").fetchone()
                if r_sat:
                    sat_cols.extend(f"{cn}({float(val):.1f}%)" for (cn, _), val in zip(sb, r_sat) if val is not None and float(val) >= 99.0)
        t3_rows: List[Tuple[str, ...]] = [("PROBE_DEAD_OR_SATURATED_COLUMNS", f"DEAD_ZERO_COL={dead_cnt} ({', '.join(dead_cols[:3]) or 'none'}) | BOOL_SAT_100PCT={bool_sat_cnt} ({', '.join(bool_sat_cols[:3]) or 'none'}) | SATURATED_RADIUS_COL(>=99%)={len(sat_cols)} ({', '.join(sat_cols[:3]) or 'none'})", "FAIL" if dead_cnt > 0 else ("WARN" if (len(sat_cols) > 0 or bool_sat_cnt > 0) else "OK"))]
        t_cross_str = format_ascii_table(("Routing_Stratum", "Macro_Feature_Group", "Active_Tuples", "Local_Cols", "Iso_Cols", "Med_Cov_10m_Walk_Pct", "Med_Cov_15m_TC_Pct", "Med_Cov_15m_Auto_Pct", "Monotonicity_Viol_Cnt", "Dead_Zero_Cols"), t_cross_rows or [("-", "-", "0", "0", "0", "0.00%", "0.00%", "0.00%", "0", "0")])
        t1_str = format_ascii_table(("Feature_Kind", "Mode", "Emitted_Cols", "Avg_NonZero_Pct", "Dead_Zero_Cols", "Max_Entity_Count"), t1_rows or [("-", "-", "0", "0.00%", "0", "0")])
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        report_txt.write_text("\n".join([
            "=" * 125, "REPORT 01 — STAGE 52: DUAL WIDE FEATURE TABLES RES 12 (4 MODES, MACRO GROUPS, DISTINCT_ENTITY_ID & MONOTONICITY AUDIT)", "=" * 125, "",
            "--- TABLE 1: CROSS_SUMMARY_WIDE_FEATURES_BY_STRATUM_AND_GROUP (Routing_Stratum x Macro_Feature_Group) ---", t_cross_str, "",
            "--- TABLE 2: EMITTED WIDE COLUMNS COVERAGE BY FEATURE KIND (INDIVIDUAL vs MACRO_GROUP) & MODE ---", t1_str, "",
            "--- TABLE 3: ISOCHRONE MONOTONICITY INVARIANT PROBE (PROBE_ISOCHRONE_MONOTONICITY) ---", t2_str, "",
            "--- TABLE 4: DEAD ZERO & SATURATED RADIUS DIAGNOSTIC PROBE (PROBE_DEAD_OR_SATURATED_COLUMNS) ---", t3_str, "",
        ]), encoding="utf-8")
        return audit_pq, report_txt
