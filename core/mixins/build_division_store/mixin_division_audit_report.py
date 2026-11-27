# core/mixins/build_division_store/mixin_division_audit_report.py

import csv
from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table

_DIV_AUDIT_SQL = Path("core/sql/build_division_store/04_division_audit.sql")


class DivisionAuditReportMixin:
    """
    [REG-DL-01] & [GLOBAL-ARC-43] Loads division_levels_cfg.csv into DuckDB and emits
    audit_division_hierarchy.parquet + 01_report_division_hierarchy_and_blindspots.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def resolve_division_level_specs(config: Dict[str, Any]) -> List[Tuple[int, str, str]]:
        """[REG-DL-01] & [GLOBAL-ARC-25] Resolves deterministic sorted (hierarchy_level, level_slug, output_filename) specs from division_levels_cfg.csv."""
        raw_path = str(config["build_division_store.division_levels_cfg_csv"]).strip()
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if fallback_path.exists():
                csv_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] Missing division_levels_cfg.csv: '{csv_path.as_posix()}'."
                )
        specs_by_lvl: Dict[int, Tuple[int, str, str]] = {}
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        for row in csv.DictReader(lines):
            if row["enabled"].strip().lower() != "true":
                continue
            lvl = int(row["hierarchy_level"].strip())
            slug = row["level_slug"].strip()
            out_fname = row["output_filename"].strip()
            specs_by_lvl[lvl] = (lvl, slug, out_fname)
        return [specs_by_lvl[k] for k in sorted(specs_by_lvl)]

    def get_division_levels_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        return self.load_cfg_csv_to_temp_table(
            "build_division_store.division_levels_cfg_csv", "tmp_cfg_division_levels"
        )

    def generate_division_audit_report(self: Any, out_dir: Path) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_division_hierarchy.parquet"
        report_txt = reports_dir / "01_report_division_hierarchy_and_blindspots.txt"

        self.conn.execute(_DIV_AUDIT_SQL.read_text(encoding="utf-8"))
        reg_rows = self.export_audit_parquet(
            "SELECT * FROM tmp_division_audit_regional ORDER BY region, hierarchy_level, subtype", audit_pq
        )
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                f"L{int(r[1])}",
                str(r[2]),
                f"{int(r[3]):,}",
                f"{int(r[4]):,}",
                f"{int(r[5]):,}",
                f"{float(r[6]):.4f}",
                f"{float(r[7]):.4f}",
                str(r[8]),
            )
            for r in reg_rows
        ]

        chain_rows = self.conn.execute(
            "SELECT region, leaf_level, leaf_subtype, lineage_chain FROM tmp_division_audit_chains"
        ).fetchall()
        t2_rows: List[Tuple[str, ...]] = [
            (str(r[0]), f"L{int(r[1])}", str(r[2]), str(r[3])) for r in chain_rows
        ]

        probe_q = (
            "SELECT "
            "COUNT(*) FILTER (WHERE region IN (SELECT DISTINCT TRIM(region_scope) FROM tmp_cfg_division_levels "
            "WHERE LOWER(TRIM(enabled)) = 'true' AND CAST(TRIM(hierarchy_level) AS INTEGER) = 3 "
            "AND LOWER(TRIM(is_extra_provincial_fallback)) = 'false' AND TRIM(region_scope) != '*' "
            "AND LOWER(TRIM(overture_subtypes_pipe)) NOT LIKE '%localadmin%') AND hierarchy_level = 3 AND subtype = 'localadmin' "
            "AND EXISTS (SELECT 1 FROM tmp_reconciled_divisions c WHERE c.region = tmp_reconciled_divisions.region AND c.subtype IN ('county', 'macrocounty'))), "
            "COUNT(*) FILTER (WHERE hierarchy_level = 4 AND (COALESCE(parent_subtype, '') = 'locality' OR NOT COALESCE(has_area_poly, FALSE))), "
            "COUNT(*) FILTER (WHERE hierarchy_level BETWEEN 2 AND 5 AND (parent_division_id IS NULL OR TRIM(parent_division_id) = '')), "
            "COUNT(*) FILTER (WHERE hierarchy_level BETWEEN 2 AND 5 AND parent_division_id IS NOT NULL AND TRIM(parent_division_id) != '' "
            "AND NOT EXISTS (SELECT 1 FROM tmp_reconciled_divisions p WHERE p.division_id = tmp_reconciled_divisions.parent_division_id)), "
            "COUNT(*) FILTER (WHERE hierarchy_level = 4 "
            "AND NOT EXISTS (SELECT 1 FROM tmp_reconciled_divisions p WHERE p.division_id = tmp_reconciled_divisions.parent_division_id AND p.hierarchy_level IN (2, 3))) "
            "FROM tmp_reconciled_divisions"
        )
        p_row = self.conn.execute(probe_q).fetchone() or (0, 0, 0, 0, 0)
        l3_coll, l4_leak, orphans, dangling_refs, orphan_l4 = (int(p_row[i]) for i in range(5))
        bridge_pq = out_dir / "division_h3_res9_bridge.parquet"
        bridge_leak = 0
        if bridge_pq.is_file():
            b_row = self.conn.execute(
                f"SELECT COUNT(DISTINCT b.division_id) FROM read_parquet('{bridge_pq.as_posix()}') AS b "
                "LEFT JOIN tmp_reconciled_divisions AS r ON b.division_id = r.division_id "
                "WHERE r.division_id IS NULL OR r.geom_wkb_wgs84 IS NULL OR ST_IsEmpty(ST_GeomFromWKB(r.geom_wkb_wgs84))"
            ).fetchone()
            bridge_leak = int(b_row[0]) if b_row else 0
        leaf_row = self.conn.execute(
            "SELECT COUNT(*) FROM tmp_reconciled_divisions AS r "
            "WHERE (r.geom_wkb_wgs84 IS NULL OR ST_IsEmpty(ST_GeomFromWKB(r.geom_wkb_wgs84))) "
            "AND NOT EXISTS (SELECT 1 FROM tmp_reconciled_divisions AS c "
            "WHERE c.parent_division_id = r.division_id AND c.geom_wkb_wgs84 IS NOT NULL "
            "AND NOT ST_IsEmpty(ST_GeomFromWKB(c.geom_wkb_wgs84)))"
        ).fetchone()
        leaf_leak = int(leaf_row[0]) if leaf_row else 0
        t3_rows: List[Tuple[str, ...]] = [
            ("PROBE_WAL_VLG_L3_COLLISION", f"polluting_localadmin_in_L3={l3_coll}", "OK" if l3_coll == 0 else "WARN"),
            ("PROBE_L4_SECTIONS_LEAK", f"invalid_sections_or_pt_in_L4={l4_leak}", "OK" if l4_leak == 0 else "WARN"),
            (
                "PROBE_ORPHAN_PARENTS",
                f"missing_parent_in_L2_L5={orphans} | dangling_parent_ref_in_L2_L5={dangling_refs} | orphan_l4_communes={orphan_l4}",
                "OK" if (orphans == 0 and dangling_refs == 0 and orphan_l4 == 0) else "WARN",
            ),
            (
                "PROBE_HALO_BBOX_TIGHTNESS",
                f"out_of_halo_bridge_divs={bridge_leak} | out_of_halo_leaf_contours={leaf_leak}",
                "OK" if (bridge_leak == 0 and leaf_leak == 0) else "FAIL",
            ),
        ]

        t1_str = format_ascii_table(
            ("Region", "Level", "Subtype", "Total_Divs", "With_Polygon", "Point_Buffered", "Min_Area_km2", "Max_Area_km2", "Sample_FR_NL"),
            t1_rows or [("-", "-", "-", "0", "0", "0", "0.0000", "0.0000", "-")],
        )
        t2_str = format_ascii_table(
            ("Region", "Leaf_Level", "Leaf_Subtype", "Reconstructed_Lineage_Chain (Leaf -> ... -> L1)"),
            t2_rows or [("-", "-", "-", "<EMPTY>")],
        )
        t3_str = format_ascii_table(("Blindspot Probe", "Diagnostic Metric", "Status"), t3_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 115,
                "REPORT 01 — REGIONALIZED ADMINISTRATIVE DIVISION HIERARCHY & BLINDSPOT PROBES",
                "=" * 115, "",
                "--- TABLE 1: REGIONAL BREAKDOWN (REGION x HIERARCHY_LEVEL x SUBTYPE) ---", t1_str, "",
                "--- TABLE 2: RECONSTRUCTED HIERARCHICAL LINEAGE CHAINS (UP TO 15 SAMPLES) ---", t2_str, "",
                "--- TABLE 3: REGIONAL TOPOLOGY & HIERARCHY BLINDSPOT PROBES ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        if bridge_leak > 0 or leaf_leak > 0:
            raise ValueError(
                f"[REG-DL-01] [REG-DL-02] Halo BBOX leak detected in build_division_store: "
                f"out_of_halo_bridge_divs={bridge_leak}, out_of_halo_leaf_contours={leaf_leak}."
            )
        return audit_pq, report_txt
