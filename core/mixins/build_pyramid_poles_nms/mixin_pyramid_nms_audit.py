# core/mixins/build_pyramid_poles_nms/mixin_pyramid_nms_audit.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.udfs.udfs_polyfill_flat import compute_h3_center_child_grid_dist_arrow_table
from core.utils.utils_stats import format_ascii_table

_STRATA_ORDER = (
    "nms_n1_retail_daily",
    "nms_n1_transit_hub_surface",
    "nms_n2_quarter_commercial",
    "nms_n2_health_care_local",
    "nms_n2_leisure_green_culture",
    "nms_n3_urban_core_hub",
)


class PyramidNmsAuditMixin:
    """
    [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-25], [GLOBAL-ARC-27], [GLOBAL-ARC-43] & [GLOBAL-ARC-45]
    Loads pyramid NMS CSV configs, enforces zero orphan poles, and emits the 3-table ASCII & Parquet audit report.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_pyramid_strata_nms_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads pyramid_strata_nms_cfg.csv, routing_tuples_cfg.csv, and brands_affluence_cfg.csv into DuckDB."""
        if getattr(self, "_pyramid_strata_nms_cfg_cache", None) is None:
            for k, default_p, tbl in (
                ("build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv", "config/csv/pyramid_strata_nms_cfg.csv", "tmp_cfg_pyramid_strata_25"),
                ("build_pyramid_poles_nms.routing_tuples_cfg_csv", "config/csv/routing_tuples_cfg.csv", "tmp_cfg_routing_tuples_25"),
                ("build_pyramid_poles_nms.brands_affluence_cfg_csv", "config/csv/brands_affluence_cfg.csv", "tmp_cfg_brands_affluence_25"),
            ):
                if k not in self.config:
                    self.config[k] = default_p
                res = self.load_cfg_csv_to_temp_table(k, tbl)
                if tbl == "tmp_cfg_pyramid_strata_25":
                    self._pyramid_strata_nms_cfg_cache = res
        return self._pyramid_strata_nms_cfg_cache

    def _compute_table1_distribution_rows(self: Any) -> List[Tuple[str, ...]]:
        """1. Computes Table 1 (DISTRIBUTION_PYRAMID_RING3_SCORES) across the 8 pyramid groups x (raw, aff, loco)."""
        q_prep = (
            "CREATE OR REPLACE TEMP TABLE tmp_audit_mag_r3_full AS SELECT am.h3_res12, "
            "COALESCE(s11.n1_ret_raw, 0.0) AS n1_ret_raw, COALESCE(s11.n1_ret_aff, 0.0) AS n1_ret_aff, COALESCE(s11.n1_ret_loco, 0.0) AS n1_ret_loco, "
            "COALESCE(s11.n1_trn_raw, 0.0) AS n1_trn_raw, COALESCE(s11.n1_trn_aff, 0.0) AS n1_trn_aff, COALESCE(s11.n1_trn_loco, 0.0) AS n1_trn_loco, "
            "COALESCE(s10.n2_com_raw, 0.0) AS n2_com_raw, COALESCE(s10.n2_com_aff, 0.0) AS n2_com_aff, COALESCE(s10.n2_com_loco, 0.0) AS n2_com_loco, "
            "COALESCE(s10.n2_hlt_raw, 0.0) AS n2_hlt_raw, COALESCE(s10.n2_hlt_aff, 0.0) AS n2_hlt_aff, COALESCE(s10.n2_hlt_loco, 0.0) AS n2_hlt_loco, "
            "COALESCE(s10.n2_lei_raw, 0.0) AS n2_lei_raw, COALESCE(s10.n2_lei_aff, 0.0) AS n2_lei_aff, COALESCE(s10.n2_lei_loco, 0.0) AS n2_lei_loco, "
            "COALESCE(s9.n3_cor_raw, 0.0) AS n3_cor_raw, COALESCE(s9.n3_cor_aff, 0.0) AS n3_cor_aff, COALESCE(s9.n3_cor_loco, 0.0) AS n3_cor_loco "
            "FROM tmp_pyramid_active_magnets am "
            "LEFT JOIN (SELECT cell_h3, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily') AS n1_ret_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily') AS n1_ret_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n1_retail_daily') AS n1_ret_loco, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n1_transit_hub_surface') AS n1_trn_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n1_transit_hub_surface') AS n1_trn_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n1_transit_hub_surface') AS n1_trn_loco FROM tmp_pyramid_ring3_scores WHERE h3_res = 11 GROUP BY 1) s11 ON am.h3_res11 = s11.cell_h3 "
            "LEFT JOIN (SELECT cell_h3, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial') AS n2_com_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial') AS n2_com_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_quarter_commercial') AS n2_com_loco, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n2_health_care_local') AS n2_hlt_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n2_health_care_local') AS n2_hlt_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_health_care_local') AS n2_hlt_loco, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n2_leisure_green_culture') AS n2_lei_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n2_leisure_green_culture') AS n2_lei_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n2_leisure_green_culture') AS n2_lei_loco FROM tmp_pyramid_ring3_scores WHERE h3_res = 10 GROUP BY 1) s10 ON am.h3_res10 = s10.cell_h3 "
            "LEFT JOIN (SELECT cell_h3, MAX(r3_score_raw) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub') AS n3_cor_raw, MAX(r3_score_aff) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub') AS n3_cor_aff, MAX(r3_score_loco) FILTER (WHERE pole_stratum_slug = 'nms_n3_urban_core_hub') AS n3_cor_loco FROM tmp_pyramid_ring3_scores WHERE h3_res = 9 GROUP BY 1) s9 ON am.h3_res9 = s9.cell_h3"
        )
        self.conn.execute(q_prep)
        specs = (
            ("N1_RETAIL_DAILY", "n1_ret"),
            ("N1_TRANSIT_SURFACE", "n1_trn"),
            ("N1_ALL", "n1_ret_{w} + n1_trn_{w}"),
            ("N2_QUARTER_COMMERCIAL", "n2_com"),
            ("N2_HEALTH_CARE_LOCAL", "n2_hlt"),
            ("N2_LEISURE_GREEN", "n2_lei"),
            ("N2_ALL", "n2_com_{w} + n2_hlt_{w} + n2_lei_{w}"),
            ("N3_URBAN_CORE_HUB", "n3_cor"),
        )
        t1_rows: List[Tuple[str, ...]] = []
        for label, col_tpl in specs:
            for w in ("raw", "aff", "loco"):
                expr = col_tpl.format(w=w) if "{w}" in col_tpl else f"{col_tpl}_{w}"
                q_stat = (
                    f"SELECT COALESCE(ROUND(COUNT(*) FILTER (WHERE ({expr}) <= 0.0) * 100.0 / NULLIF(COUNT(*), 0), 2), 0.0), "
                    f"COALESCE(ROUND(QUANTILE_CONT({expr}, 0.10), 2), 0.0), COALESCE(ROUND(QUANTILE_CONT({expr}, 0.25), 2), 0.0), "
                    f"COALESCE(ROUND(QUANTILE_CONT({expr}, 0.50), 2), 0.0), COALESCE(ROUND(QUANTILE_CONT({expr}, 0.75), 2), 0.0), "
                    f"COALESCE(ROUND(QUANTILE_CONT({expr}, 0.90), 2), 0.0), COALESCE(ROUND(MAX({expr}), 2), 0.0), "
                    f"COALESCE(ROUND(AVG({expr}), 2), 0.0) FROM tmp_audit_mag_r3_full"
                )
                r = self.conn.execute(q_stat).fetchone() or (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
                t1_rows.append((
                    label, w, f"{float(r[0]):.2f}%", f"{float(r[1]):.2f}", f"{float(r[2]):.2f}",
                    f"{float(r[3]):.2f}", f"{float(r[4]):.2f}", f"{float(r[5]):.2f}", f"{float(r[6]):.2f}", f"{float(r[7]):.2f}",
                ))
        return t1_rows

    def _compute_table2_and_table3_rows(
        self: Any, out_elected_poles_table: str
    ) -> Tuple[List[Tuple[str, ...]], List[Tuple[str, ...]]]:
        """1. Enforces orphan_poles_cnt == 0 [REG-VAL-08] and computes Table 2 and Table 3 rows."""
        orph_row = self.conn.execute(
            f"SELECT COUNT(*) FROM {out_elected_poles_table} WHERE COALESCE(target_res11, 0) <= 0"
        ).fetchone()
        orphan_cnt = int(orph_row[0]) if orph_row else 0
        if orphan_cnt > 0:
            raise ValueError(
                f"[REG-VAL-08] [GLOBAL-ARC-27] Found {orphan_cnt} orphan elected NMS poles without origin_res11 anchor."
            )

        t2_rows: List[Tuple[str, ...]] = []
        for slug in _STRATA_ORDER:
            for w in ("raw", "aff", "loco"):
                sc, im, mr = f"r3_score_{w}", f"is_max_{w}", f"mean_{w}_res8"
                el_w = f"({im} AND {sc} >= tau_abs_floor AND ({sc} >= tau_med_urban OR (is_rural_block AND ({sc} / GREATEST(0.5, {mr})) >= rel_res8_ratio)))"
                el_raw = "(is_max_raw AND r3_score_raw >= tau_abs_floor AND (r3_score_raw >= tau_med_urban OR (is_rural_block AND (r3_score_raw / GREATEST(0.5, mean_raw_res8)) >= rel_res8_ratio)))"
                q_t2 = (
                    f"SELECT COUNT(*) FILTER (WHERE {im} AND {sc} > 0), "
                    f"COUNT(*) FILTER (WHERE {im} AND {sc} >= tau_low), "
                    f"COUNT(*) FILTER (WHERE {im} AND {sc} >= tau_med_urban), "
                    f"COUNT(*) FILTER (WHERE {im} AND {sc} >= tau_high), "
                    f"COUNT(*) FILTER (WHERE {el_w} AND {sc} >= tau_med_urban), "
                    f"COUNT(*) FILTER (WHERE {el_w} AND {sc} < tau_med_urban), "
                    f"COUNT(*) FILTER (WHERE {el_w}), "
                    f"COALESCE(ROUND(COUNT(*) FILTER (WHERE {el_w} AND {el_raw}) * 100.0 / NULLIF(COUNT(*) FILTER (WHERE {el_w}), 0), 1), 100.0) "
                    f"FROM tmp_pyramid_nms_evaluated WHERE pole_stratum_slug = '{slug}'"
                )
                r2 = self.conn.execute(q_t2).fetchone() or (0, 0, 0, 0, 0, 0, 0, 100.0)
                t2_rows.append((
                    slug, w, str(int(r2[0])), str(int(r2[1])), str(int(r2[2])), str(int(r2[3])),
                    str(int(r2[4])), str(int(r2[5])), str(int(r2[6])), f"{float(r2[7]):.1f}%",
                ))

        raw_pairs = [
            (int(r[0]), int(r[1]), int(r[2]))
            for r in self.conn.execute(
                f"SELECT DISTINCT elected_cell_h3, elected_h3_res, target_res11 FROM {out_elected_poles_table}"
            ).fetchall()
        ]
        dist_arrow = compute_h3_center_child_grid_dist_arrow_table(raw_pairs)
        self.conn.register("tmp_pole_center_dists_arrow", dist_arrow)
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_pole_center_dists AS SELECT * FROM tmp_pole_center_dists_arrow")
        self.conn.unregister("tmp_pole_center_dists_arrow")

        t3_rows: List[Tuple[str, ...]] = []
        for slug in (*_STRATA_ORDER, "TOTAL"):
            wh = "" if slug == "TOTAL" else f"WHERE p.pole_stratum_slug = '{slug}'"
            q_t3 = (
                f"SELECT COUNT(*), COUNT(*) FILTER (WHERE p.target_res11 > 0), "
                f"COALESCE(ROUND(COUNT(*) FILTER (WHERE p.target_res11 > 0) * 100.0 / NULLIF(COUNT(*), 0), 2), 100.0), "
                f"COUNT(*) FILTER (WHERE COALESCE(p.target_res11, 0) <= 0), "
                f"COUNT(*) FILTER (WHERE COALESCE(d.ring_dist_r11, 99) = 0), "
                f"COALESCE(MAX(d.ring_dist_r11), 0) "
                f"FROM {out_elected_poles_table} p "
                f"LEFT JOIN tmp_pole_center_dists d ON p.elected_cell_h3 = d.elected_cell_h3 AND p.target_res11 = d.origin_res11 {wh}"
            )
            r3 = self.conn.execute(q_t3).fetchone() or (0, 0, 100.0, 0, 0, 0)
            t3_rows.append((
                slug, str(int(r3[0])), str(int(r3[1])), f"{float(r3[2]):.2f}%",
                str(int(r3[3])), str(int(r3[4])), str(int(r3[5])),
            ))
        return t2_rows, t3_rows

    def generate_pyramid_nms_audit_report(
        self: Any,
        out_dir: Path,
        out_pyramid_scores_table: str,
        out_elected_poles_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_pyramid_ring3_and_nms_poles.parquet and writes 01_report_pyramid_ring3_and_nms_poles.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_pyramid_ring3_and_nms_poles.parquet"
        report_txt = reports_dir / "01_report_pyramid_ring3_and_nms_poles.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        t1_rows = self._compute_table1_distribution_rows()
        t2_rows, t3_rows = self._compute_table2_and_table3_rows(out_elected_poles_table)
        self.conn.execute(
            f"COPY (SELECT * FROM {out_elected_poles_table}) TO '{audit_pq.as_posix()}' "
            f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        t1_str = format_ascii_table(
            ("Stratum_Group", "Scheme", "pct_zeros", "p10", "p25", "p50", "p75", "p90", "max", "mean"),
            t1_rows,
        )
        t2_str = format_ascii_table(
            ("pole_stratum_slug", "Scheme", "local_max_gt0", "elected_tau_low", "elected_tau_med_urban", "elected_tau_high", "urban_abs_cnt", "rural_rel_res8_cnt", "elected_adaptive_be", "spatial_stability_pct_vs_raw"),
            t2_rows,
        )
        t3_str = format_ascii_table(
            ("pole_stratum_slug", "total_elected_poles", "attached_origin_res11_cnt", "attached_pct", "orphan_cnt", "exact_center_match_cnt", "max_ring_dist_r11"),
            t3_rows,
        )
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — BUILD PYRAMID POLES NMS: MULTI-SCALE RING-3 SCORES, ADAPTIVE BE NMS (k=3) & ORIGIN RES 11 ATTACHMENT",
                "=" * 125, "",
                "--- TABLE 1: DISTRIBUTION_PYRAMID_RING3_SCORES ---", t1_str, "",
                "--- TABLE 2: BENCHMARK_NMS_K3_THRESHOLD_REGIMES ---", t2_str, "",
                "--- TABLE 3: AUDIT_ORIGIN_RES11_ANCHOR_ATTACHMENT ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
