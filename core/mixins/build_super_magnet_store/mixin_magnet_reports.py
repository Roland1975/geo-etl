# core/mixins/build_super_magnet_store/mixin_magnet_reports.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class MagnetReportsMixin:
    """
    [REG-SUPER-01] & [TOOL-DEVEX-01] Generates the 4 direct ASCII reports in
    18_build_super_magnet_store/reports/ (tuples, distributions/empty-shells, POI brands, BOSA units).
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _write_tuples_and_magnet_dist_reports(
        self, reports_dir: Path, idx_table: str, feat_table: str
    ) -> List[Path]:
        """
        1. Writes 01_report_tuples_subtype_class.txt (all (subtype+class) tuples and Res 9 footprint %).
        2. Writes 02_report_magnet_distributions_and_empty_shells.txt (distances and zero-warn checks).
        """
        tot_r9_row = self.conn.execute(f"SELECT GREATEST(COUNT(DISTINCT h3_res9), 1) FROM {idx_table}").fetchone()
        tot_r9 = int(tot_r9_row[0]) if tot_r9_row else 1
        q1 = f"SELECT entity_role, tuple_slug, primary_cat, secondary_cat, COUNT(*), COUNT(DISTINCT h3_res12), COUNT(DISTINCT h3_res9), ROUND(COUNT(DISTINCT h3_res9)*100.0/{tot_r9}, 2) FROM {feat_table} GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC, 2 ASC"
        r1: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(r[2]), str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", f"{int(r[6]):,}", f"{float(r[7]):.2f}%") for r in self.conn.execute(q1).fetchall()]
        f1 = reports_dir / "01_report_tuples_subtype_class.txt"
        t1_str = format_ascii_table(("Role", "Tuple Slug", "Primary Cat", "Secondary Cat", "Entities", "Res 12 Magnets", "Res 9 Cells", "Res 9 Footprint %"), r1 or [("-", "-", "-", "-", "0", "0", "0", "0.00%")])
        f1.write_text("\n".join(["=" * 115, f"REPORT 01 — SUBTYPE+CLASS TUPLES INVENTORY (Active Res 9 Cells: {tot_r9:,})", "=" * 115, "", t1_str, ""]), encoding="utf-8")

        q2a = f"SELECT entity_role, COUNT(*), COUNT(*) FILTER (WHERE magnet_id IS NOT NULL), ROUND(COALESCE(MEDIAN(dist_centroid_m), 0.0), 2), ROUND(COALESCE(MEDIAN(dist_facade_m), 0.0), 2), ROUND(COALESCE(QUANTILE_CONT(dist_facade_m, 0.90), 0.0), 2), ROUND(COUNT(*) FILTER (WHERE dist_facade_m <= 15.0)*100.0/GREATEST(COUNT(*),1), 2) FROM {feat_table} GROUP BY 1 ORDER BY 2 DESC"
        r2a: List[Tuple[str, ...]] = [(str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}m", f"{float(r[4]):.2f}m", f"{float(r[5]):.2f}m", f"{float(r[6]):.2f}%") for r in self.conn.execute(q2a).fetchall()]
        q2b = f"SELECT COUNT(*), COUNT(*) FILTER (WHERE div_hash_id = 0), COUNT(*) FILTER (WHERE daas_confidence_score < 0.25), ROUND(AVG(built_coverage_2d), 3), ROUND(AVG(floor_area_ratio_3d), 3), ROUND(AVG(affluence_brand_score), 1), ROUND(AVG(daas_confidence_score), 3) FROM {idx_table}"
        m_row = self.conn.execute(q2b).fetchone() or (0, 0, 0, 0.0, 0.0, 50.0, 0.0)
        r2b: List[Tuple[str, ...]] = [
            ("Total Active H3 Res 12 Road Magnets", f"{int(m_row[0]):,}", "OK"),
            ("Magnets Missing Division Hash (div_hash_id = 0)", f"{int(m_row[1]):,}", "OK" if int(m_row[1]) == 0 else "WARN"),
            ("Magnets with Low DaaS Confidence (< 0.25)", f"{int(m_row[2]):,}", "OK"),
            ("Mean Built Coverage 2D / Mean 3D FAR", f"{float(m_row[3]):.3f} / {float(m_row[4]):.3f}", "OK"),
            ("Mean Affluence Score / Mean DaaS Confidence", f"{float(m_row[5]):.1f} / {float(m_row[6]):.3f}", "OK"),
        ]
        f2 = reports_dir / "02_report_magnet_distributions_and_empty_shells.txt"
        t2a_str = format_ascii_table(("Entity Role", "Total", "Snapped", "Med Centroid", "Med Facade", "P90 Facade", "<= 15m %"), r2a or [("-", "0", "0", "0.0m", "0.0m", "0.0m", "0.0%")])
        t2b_str = format_ascii_table(("Diagnostic Metric", "Value", "Status"), r2b)
        f2.write_text("\n".join(["=" * 115, "REPORT 02 — FACADE DISTANCE DISTRIBUTIONS & ANTI-EMPTY-SHELL HEALTH CHECK", "=" * 115, "", "--- TABLE 1: CENTROID VS FACADE DISTANCE DISTRIBUTION ---", t2a_str, "", "--- TABLE 2: DAAS & ANTI-EMPTY-SHELL HEALTH SUMMARY ---", t2b_str, ""]), encoding="utf-8")
        return [f1, f2]

    def generate_super_magnet_ascii_reports(
        self, out_dir: Path, idx_table: str, feat_table: str
    ) -> List[Path]:
        """
        1. Generates Reports 01 & 02 via _write_tuples_and_magnet_dist_reports.
        2. Generates Report 03 (POI Brands & Chains) and Report 04 (BOSA Unit & 3D Floor Patterns).
        """
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        written = self._write_tuples_and_magnet_dist_reports(reports_dir, idx_table, feat_table)

        q3 = "SELECT COALESCE(NULLIF(TRIM(brand_name), ''), NULLIF(TRIM(name_fr), ''), '<UNNAMED>'), primary_cat, COUNT(*), COUNT(DISTINCT h3_res9) FROM tmp_poi_magnet_links GROUP BY 1, 2 HAVING COUNT(*) >= 2 ORDER BY 3 DESC, 1 ASC LIMIT 120"
        r3: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}") for r in self.conn.execute(q3).fetchall()]
        f3 = reports_dir / "03_inventory_poi_brands_and_chains.txt"
        t3_str = format_ascii_table(("Brand / Chain Label", "Primary Category", "POI Count", "Res 9 Cells"), r3 or [("<NONE>", "-", "0", "0")])
        f3.write_text("\n".join(["=" * 105, "REPORT 03 — POI BRANDS & COMMERCIAL CHAINS INVENTORY (Occurrences >= 2)", "=" * 105, "", t3_str, ""]), encoding="utf-8")

        q4 = "SELECT CASE WHEN n_units = 0 THEN '0_SINGLE_OR_NO_UNIT' WHEN n_units BETWEEN 1 AND 2 THEN '1_SMALL_1_2_UNITS' WHEN n_units BETWEEN 3 AND 9 THEN '2_MEDIUM_3_9_UNITS' ELSE '3_LARGE_10_PLUS_UNITS' END AS grp, COUNT(*), ROUND(AVG(area_2d_m2), 1), ROUND(MEDIAN(est_floors), 1), ROUND(AVG(bld_3d_conf), 3) FROM tmp_bld_3d_enriched GROUP BY 1 ORDER BY 1 ASC"
        r4: List[Tuple[str, ...]] = [(str(r[0]), f"{int(r[1]):,}", f"{float(r[2]):.1f} m2", f"{float(r[3]):.1f}", f"{float(r[4]):.3f}") for r in self.conn.execute(q4).fetchall()]
        f4 = reports_dir / "04_audit_bosa_unit_patterns.txt"
        t4_str = format_ascii_table(("Building BOSA Unit Tier", "Buildings", "Avg 2D Area", "Med Est Floors", "Avg 3D Conf"), r4 or [("NONE", "0", "0.0 m2", "0.0", "0.000")])
        f4.write_text("\n".join(["=" * 105, "REPORT 04 — BOSA APARTMENT UNITS & 4-TIER 3D FLOOR CASCADE AUDIT", "=" * 105, "", t4_str, ""]), encoding="utf-8")
        written.extend([f3, f4])
        return written
