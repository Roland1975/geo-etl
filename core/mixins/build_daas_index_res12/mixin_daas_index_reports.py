# core/mixins/build_daas_index_res12/mixin_daas_index_reports.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class DaasIndexReportsMixin:
    """
    [REG-SUPER-01] & [GLOBAL-ARC-43] Materializes the 3 Parquet audit tables and emits the 3 ASCII reports
    in 21_build_daas_index_res12/reports/ (BOSA 3D floor cascade, POI brands inventory, and DaaS 24 variables health).
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _write_bosa_3d_and_brands_reports(
        self: Any, reports_dir: Path, rg_size: int
    ) -> List[Path]:
        """1. Writes Report 01 (BOSA 3D Floor Cascade) and Report 02 (POI Brands & Commercial Chains Inventory)."""
        pq_bosa = reports_dir / "audit_bosa_3d_cascade.parquet"
        txt_bosa = reports_dir / "01_audit_bosa_3d_floor_cascade.txt"
        q_bosa = (
            "SELECT CASE WHEN n_units = 0 THEN '0_SINGLE_OR_NO_UNIT' WHEN n_units BETWEEN 1 AND 2 THEN '1_SMALL_1_2_UNITS' "
            "WHEN n_units BETWEEN 3 AND 9 THEN '2_MEDIUM_3_9_UNITS' ELSE '3_LARGE_10_PLUS_UNITS' END::VARCHAR AS bosa_unit_tier, "
            "COUNT(*)::BIGINT AS buildings, COUNT(*) FILTER (WHERE is_residential_locked)::BIGINT AS locked_res_cnt, "
            "ROUND(COALESCE(AVG(area_2d_m2), 0.0), 1)::DOUBLE AS avg_2d_area, "
            "ROUND(COALESCE(MEDIAN(est_floors), 0.0), 1)::DOUBLE AS med_est_floors, "
            "ROUND(COALESCE(AVG(bld_3d_conf), 0.0), 3)::DOUBLE AS avg_3d_conf "
            "FROM tmp_bld_3d_enriched GROUP BY 1 ORDER BY 1 ASC"
        )
        self.conn.execute(
            f"COPY ({q_bosa}) TO '{pq_bosa.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        r1: List[Tuple[str, ...]] = [
            (str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.1f} m2", f"{float(r[4]):.1f}", f"{float(r[5]):.3f}")
            for r in self.conn.execute(f"SELECT * FROM read_parquet('{pq_bosa.as_posix()}')").fetchall()
        ]
        t1_str = format_ascii_table(
            ("Building_BOSA_Unit_Tier", "Buildings", "Locked_Res_Cnt", "Avg_2D_Area", "Med_Est_Floors", "Avg_3D_Conf"),
            r1 or [("0_SINGLE_OR_NO_UNIT", "0", "0", "0.0 m2", "0.0", "0.000")],
        )
        txt_bosa.write_text(
            "\n".join([
                "=" * 110,
                "REPORT 01 — BOSA APARTMENT UNITS, RESIDENTIAL LOCK & 4-TIER 3D FLOOR CASCADE AUDIT",
                "=" * 110, "", t1_str, "",
            ]),
            encoding="utf-8",
        )

        pq_brands = reports_dir / "audit_poi_brands_inventory.parquet"
        txt_brands = reports_dir / "02_inventory_poi_brands_and_chains.txt"
        q_brands = (
            "SELECT COALESCE(NULLIF(TRIM(brand_label), ''), '<UNNAMED>')::VARCHAR AS brand_label, "
            "primary_cat::VARCHAR AS primary_cat, affluence_tier::VARCHAR AS tier, brand_score::DOUBLE AS score, "
            "gravity_weight::DOUBLE AS gravity_weight, "
            "COUNT(*)::BIGINT AS poi_count, COUNT(DISTINCT h3_res9)::BIGINT AS res9_cells "
            "FROM tmp_poi_brands_classified GROUP BY 1, 2, 3, 4, 5 "
            "ORDER BY (CASE WHEN tier != 'neutral' THEN 0 ELSE 1 END) ASC, poi_count DESC, brand_label ASC LIMIT 120"
        )
        self.conn.execute(
            f"COPY ({q_brands}) TO '{pq_brands.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        r2: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{float(r[3]):.1f}", f"{float(r[4]):.2f}", f"{int(r[5]):,}", f"{int(r[6]):,}")
            for r in self.conn.execute(f"SELECT * FROM read_parquet('{pq_brands.as_posix()}')").fetchall()
        ]
        t2_str = format_ascii_table(
            ("Brand / Chain Label", "Primary Category", "Tier", "Score", "Gravity Weight", "POI Count", "Res 9 Cells"),
            r2 or [("<NONE>", "-", "neutral", "50.0", "1.00", "0", "0")],
        )
        txt_brands.write_text(
            "\n".join([
                "=" * 110,
                "REPORT 02 — POI BRANDS & COMMERCIAL CHAINS INVENTORY (CLASSIFIED VIA BRANDS_AFFLUENCE_CFG.CSV)",
                "=" * 110, "", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return [txt_bosa, txt_brands]

    def generate_daas_index_audit_reports(
        self: Any, out_dir: Path, out_magnet_index_table: str
    ) -> List[Path]:
        """1. Materializes all 3 Parquet audit tables and writes Reports 01, 02, and 03."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        rg_size = int(self.config["global.parquet_row_group_size"])
        written = self._write_bosa_3d_and_brands_reports(reports_dir, rg_size)

        pq_daas = reports_dir / "audit_daas_variables_health.parquet"
        txt_daas = reports_dir / "03_report_daas_24_variables_and_blindspots.txt"
        var_cfg = self.get_daas_variables_cfg()
        var_queries: List[str] = []
        for idx, (v_name, v_row) in enumerate(var_cfg.items(), start=1):
            if v_row["enabled"].strip().lower() != "true":
                continue
            fam = v_row["var_family"].strip()
            var_queries.append(
                f"SELECT {idx}::INTEGER AS ord_idx, '{v_name}'::VARCHAR AS var_name, '{fam}'::VARCHAR AS var_family, "
                f"ROUND(COALESCE(MIN({v_name}), 0.0), 3)::DOUBLE AS min_val, "
                f"ROUND(COALESCE(QUANTILE_CONT({v_name}, 0.10), 0.0), 3)::DOUBLE AS p10_val, "
                f"ROUND(COALESCE(MEDIAN({v_name}), 0.0), 3)::DOUBLE AS median_val, "
                f"ROUND(COALESCE(AVG({v_name}), 0.0), 3)::DOUBLE AS mean_val, "
                f"ROUND(COALESCE(QUANTILE_CONT({v_name}, 0.90), 0.0), 3)::DOUBLE AS p90_val, "
                f"ROUND(COALESCE(MAX({v_name}), 0.0), 3)::DOUBLE AS max_val, "
                f"COUNT(*) FILTER (WHERE {v_name} IS NULL)::BIGINT AS null_cnt FROM {out_magnet_index_table}"
            )
        u_sql = (
            "SELECT var_name, var_family, min_val, p10_val, median_val, mean_val, p90_val, max_val, null_cnt "
            "FROM (" + " UNION ALL ".join(var_queries) + ") ORDER BY ord_idx ASC"
        )
        self.conn.execute(
            f"COPY ({u_sql}) TO '{pq_daas.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), f"{float(r[2]):.3f}", f"{float(r[3]):.3f}", f"{float(r[4]):.3f}",
                f"{float(r[5]):.3f}", f"{float(r[6]):.3f}", f"{float(r[7]):.3f}", f"{int(r[8]):,}",
            )
            for r in self.conn.execute(f"SELECT * FROM read_parquet('{pq_daas.as_posix()}')").fetchall()
        ]

        q_h = (
            f"SELECT COUNT(*), COUNT(*) FILTER (WHERE div_hash_id = 0), COUNT(*) FILTER (WHERE daas_confidence_score < 0.25), "
            f"ROUND(COALESCE(AVG(built_coverage_2d), 0.0), 3), ROUND(COALESCE(AVG(floor_area_ratio_3d), 0.0), 3), "
            f"ROUND(COALESCE(AVG(affluence_brand_score), 50.0), 1), ROUND(COALESCE(AVG(daas_confidence_score), 0.0), 3) "
            f"FROM {out_magnet_index_table}"
        )
        m_row = self.conn.execute(q_h).fetchone() or (0, 0, 0, 0.0, 0.0, 50.0, 0.0)
        t2_rows: List[Tuple[str, ...]] = [
            ("Total Active H3 Res 12 Road Magnets", f"{int(m_row[0]):,}", "OK"),
            ("Magnets Missing Division Hash (div_hash_id = 0)", f"{int(m_row[1]):,}", "OK" if int(m_row[1]) == 0 else "WARN"),
            ("Magnets with Low DaaS Confidence (< 0.25)", f"{int(m_row[2]):,}", "OK"),
            ("Mean Built Coverage 2D / Mean 3D FAR", f"{float(m_row[3]):.3f} / {float(m_row[4]):.3f}", "OK"),
            ("Mean Affluence Score / Mean DaaS Confidence", f"{float(m_row[5]):.1f} / {float(m_row[6]):.3f}", "OK"),
        ]

        q_probe = (
            f"SELECT magnet_id, h3_res12, COALESCE(street_fr, street_nl, '-'), n_bosa_units, residential_purity_3d "
            f"FROM {out_magnet_index_table} WHERE n_bosa_units > 0 AND residential_purity_3d <= 0.0 "
            f"ORDER BY n_bosa_units DESC, h3_res12 ASC LIMIT 5"
        )
        p_rows = self.conn.execute(q_probe).fetchall()
        p_det = ", ".join(f"{r[0]}({r[2]}:{r[3]}u)" for r in p_rows) if p_rows else "NONE"
        t3_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_BOSA_ZERO_RESIDENTIAL_PURITY",
                f"magnets_with_bosa_units_and_0_res_purity={len(p_rows)} ({p_det})",
                "OK" if not p_rows else "WARN",
            )
        ]

        t1_s = format_ascii_table(("Variable_Name", "Family", "Min", "P10", "Median", "Mean", "P90", "Max", "Null_Cnt"), t1_rows)
        t2_s = format_ascii_table(("Diagnostic Metric", "Value", "Status"), t2_rows)
        t3_s = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        txt_daas.write_text(
            "\n".join([
                "=" * 118,
                "REPORT 03 — DAAS VARIABLES DISTRIBUTIONS, ANTI-EMPTY-SHELL SUMMARY & BOSA RESIDENTIAL PURITY PROBE",
                "=" * 118, "",
                "--- TABLE 1: DAAS VARIABLES & CONFIDENCE SCORES DISTRIBUTIONS ---", t1_s, "",
                "--- TABLE 2: ANTI-EMPTY-SHELL & DAAS HEALTH SUMMARY ---", t2_s, "",
                "--- TABLE 3: BOSA RESIDENTIAL PURITY ANOMALY PROBE (PROBE_BOSA_ZERO_RESIDENTIAL_PURITY) ---", t3_s, "",
            ]),
            encoding="utf-8",
        )
        written.append(txt_daas)
        return written
