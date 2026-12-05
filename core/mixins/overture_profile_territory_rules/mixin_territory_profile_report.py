# core/mixins/overture_profile_territory_rules/mixin_territory_profile_report.py

import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class TerritoryProfileReportMixin:
    """
    [REG-DL-03], [GLOBAL-ARC-25], [GLOBAL-ARC-43] & [TOOL-AUDIT-00]
    Loads multi-country address/3D rules CSVs (zero TOI filter), writes profiles_manifest.json
    atomically with SHA-256 digests and emits Stage 40 territory profile audit reports.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def load_all_profile_rules_cfg(self: Any) -> Dict[str, str]:
        """[REG-DL-03] [GLOBAL-ARC-25] Compiles multi-country DuckDB CASE SQL rules from building_3d & street_lexical CSVs."""
        b3d_raw = str(self.config["overture_profile_territory_rules.building_3d_rules_cfg_csv"]).strip()
        lex_raw = str(self.config["overture_profile_territory_rules.street_lexical_rules_cfg_csv"]).strip()
        b3d_path = Path(b3d_raw) if Path(b3d_raw).exists() else Path("config/csv") / Path(b3d_raw).name
        lex_path = Path(lex_raw) if Path(lex_raw).exists() else Path("config/csv") / Path(lex_raw).name
        if not b3d_path.exists() or not lex_path.exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-25] [REG-DL-03] Missing profile rules CSV: b3d={b3d_path.as_posix()}, lex={lex_path.as_posix()}."
            )

        with b3d_path.open("r", encoding="utf-8", newline="") as fh:
            b3d_lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        excl_by_c: Dict[str, List[str]] = {}
        hund_by_c: Dict[str, List[str]] = {}
        pfx_by_c: Dict[str, List[str]] = {}
        h_u_min, h_u_max, h_m_min, h_m_max = 101, 2529, 1, 29
        for row in csv.DictReader(b3d_lines):
            if row["enabled"].strip().lower() != "true":
                continue
            fam = row["rule_family"].strip().upper()
            c_iso = row["country_iso2"].strip().upper()
            pat = row["regex_or_cats_pipe"].strip()
            rkey = row["rule_key"].strip()
            if fam == "UNIT_EXCLUDE_RE" and pat and pat != "NONE":
                excl_by_c.setdefault(c_iso, []).append(pat)
            elif fam == "UNIT_HUNDRED_RE" and pat and pat != "NONE":
                hund_by_c.setdefault(c_iso, []).append(pat)
            elif fam == "UNIT_PREFIX_RE" and pat and pat != "NONE":
                pfx_by_c.setdefault(c_iso, []).append(pat)
            elif fam == "FLOOR_BOUNDS" and rkey == "hundred_unit_range":
                h_u_min, h_u_max = int(float(row["num_val_1"])), int(float(row["num_val_2"]))
            elif fam == "FLOOR_BOUNDS" and rkey == "hundred_mod_range":
                h_m_min, h_m_max = int(float(row["num_val_1"])), int(float(row["num_val_2"]))

        excl_branches = [
            f"WHEN '{c}' THEN regexp_matches(unit_upper, '{'|'.join(pats).replace(chr(39), chr(39)*2)}')"
            for c, pats in sorted(excl_by_c.items()) if c != "*"
        ]
        unit_exclude_case_sql = f"CASE country_iso2 {' '.join(excl_branches)} ELSE FALSE END" if excl_branches else "FALSE"

        hund_branches: List[str] = []
        for c, pats in sorted(hund_by_c.items()):
            if c == "*":
                continue
            esc_pat = "|".join(pats).replace("'", "''")
            if c == "BE":
                hund_branches.append(
                    f"WHEN 'BE' THEN (regexp_matches(unit_upper, '{esc_pat}') OR "
                    f"(regexp_matches(unit_upper, '^0*[1-9][0-9]{{2,3}}$') "
                    f"AND TRY_CAST(unit_upper AS INTEGER) BETWEEN {h_u_min} AND {h_u_max} "
                    f"AND (TRY_CAST(unit_upper AS INTEGER) % 100) BETWEEN {h_m_min} AND {h_m_max}))"
                )
            else:
                hund_branches.append(f"WHEN '{c}' THEN regexp_matches(unit_upper, '{esc_pat}')")
        unit_hundred_case_sql = f"CASE country_iso2 {' '.join(hund_branches)} ELSE FALSE END" if hund_branches else "FALSE"

        pfx_branches = [
            f"WHEN '{c}' THEN regexp_matches(unit_upper, '{'|'.join(pats).replace(chr(39), chr(39)*2)}')"
            for c, pats in sorted(pfx_by_c.items()) if c != "*"
        ]
        unit_prefix_case_sql = f"CASE country_iso2 {' '.join(pfx_branches)} ELSE FALSE END" if pfx_branches else "FALSE"

        with lex_path.open("r", encoding="utf-8", newline="") as fh:
            lex_lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        known_prefixes: List[str] = []
        for row in csv.DictReader(lex_lines):
            if row["enabled"].strip().lower() != "true":
                continue
            if row["rule_kind"].strip().upper() == "PREFIX":
                tok = row["token_or_regex"].strip().lower()
                if tok:
                    known_prefixes.append(tok.split()[0])
        uniq_pfx = sorted(set(known_prefixes))
        known_street_prefixes_in_sql = (
            ", ".join("'" + p.replace("'", "''") + "'" for p in uniq_pfx) if uniq_pfx else "'rue'"
        )
        return {
            "unit_exclude_case_sql": unit_exclude_case_sql,
            "unit_hundred_case_sql": unit_hundred_case_sql,
            "unit_prefix_case_sql": unit_prefix_case_sql,
            "known_street_prefixes_in_sql": known_street_prefixes_in_sql,
            "hundred_u_min": str(h_u_min),
            "hundred_u_max": str(h_u_max),
            "hundred_mod_min": str(h_m_min),
            "hundred_mod_max": str(h_m_max),
        }

    def export_derived_profile_csvs(
        self: Any,
        derived_dir: Path,
        out_poi_catalog_table: str,
        out_addr_residuals_table: str,
        out_bld_cal_table: str,
        out_places_quality_table: str,
    ) -> List[Tuple[str, Path, int]]:
        """[REG-DL-03] [GLOBAL-ARC-25] Atomically exports the 4 derived UTF-8 review/calibration CSVs under derived/profiles/."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        br_raw = str(self.config["build_daas_index_res12.brands_affluence_cfg_csv"]).strip()
        br_path = Path(br_raw) if Path(br_raw).exists() else Path("config/csv") / Path(br_raw).name
        if not br_path.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-25] [REG-DL-03] Missing brands_affluence_cfg.csv: {br_path.as_posix()}.")
        with br_path.open("r", encoding="utf-8", newline="") as fh:
            br_lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        pats = sorted({
            row["brand_pattern"].strip().lower() for row in csv.DictReader(br_lines)
            if row["enabled"].strip().lower() == "true" and row["brand_pattern"].strip() and row["brand_pattern"].strip() != "*"
        })
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ov_active_brand_pats (pat VARCHAR)")
        if pats:
            self.conn.executemany("INSERT INTO tmp_ov_active_brand_pats VALUES (?)", [(p,) for p in pats])
        review_sql = (
            f"SELECT c.*, EXISTS (SELECT 1 FROM tmp_ov_active_brand_pats bp "
            f"WHERE contains(LOWER(COALESCE(c.brand_name_primary, '') || ' ' || COALESCE(c.norm_name, '')), bp.pat))::BOOLEAN "
            f"AS is_in_brands_cfg FROM {out_poi_catalog_table} AS c "
            f"WHERE c.occurrence_count >= 2 OR c.has_explicit_brand ORDER BY c.occurrence_count DESC, c.brand_key ASC"
        )
        specs: List[Tuple[str, str, str]] = [
            ("poi_brand_chains_review_csv", "poi_brand_chains_review.csv", review_sql),
            ("address_unmatched_residuals_csv", "address_unmatched_residuals.csv", f"SELECT * FROM {out_addr_residuals_table} ORDER BY country_iso2 ASC, language_zone ASC, field_name ASC, row_count DESC, normalized_pattern ASC"),
            ("building_3d_calibration_csv", "building_3d_calibration.csv", f'SELECT * FROM {out_bld_cal_table} ORDER BY country_iso2 ASC, region_scope ASC, subtype ASC, "class" ASC'),
            ("places_quality_calibration_csv", "places_quality_calibration.csv", f"SELECT * FROM {out_places_quality_table} ORDER BY country_iso2 ASC, basic_category ASC"),
        ]
        csv_meta: List[Tuple[str, Path, int]] = []
        for key, fname, query in specs:
            target, tmp_csv = derived_dir / fname, derived_dir / f".{fname}.tmp"
            cnt_row = self.conn.execute(f"SELECT COUNT(*) FROM ({query}) AS _q").fetchone()
            n_rows = int(cnt_row[0]) if cnt_row else 0
            esc_tmp = tmp_csv.as_posix().replace("'", "''")
            self.conn.execute(f"COPY ({query}) TO '{esc_tmp}' (FORMAT CSV, HEADER true, DELIMITER ',')")
            os.replace(tmp_csv, target)
            csv_meta.append((key, target, n_rows))
        return csv_meta

    @staticmethod
    def write_profiles_manifest_atomic(
        derived_dir: Path,
        release: str,
        dataset: str,
        files_meta: List[Tuple[str, Path, int]],
        csv_meta: Optional[List[Tuple[str, Path, int]]] = None,
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 digests via hashlib.file_digest and atomically writes profiles_manifest.json."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        entries: Dict[str, Dict[str, Any]] = {}
        csv_entries: Dict[str, Dict[str, Any]] = {}
        for target_map, items in ((entries, files_meta), (csv_entries, csv_meta or [])):
            for key, fpath, row_count in items:
                sha256, size_bytes = "", 0
                if fpath.is_file():
                    with fpath.open("rb") as fh:
                        sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
                    size_bytes = fpath.stat().st_size
                target_map[key] = {"filename": fpath.name, "row_count": int(row_count), "size_bytes": int(size_bytes), "sha256": sha256}
        payload = {
            "manifest_schema": "overture_profiles_v1",
            "release": release,
            "dataset": dataset,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "artifacts": entries,
            "derived_csvs": csv_entries,
        }
        manifest_path = derived_dir / "profiles_manifest.json"
        tmp_path = derived_dir / ".profiles_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_territory_profile_report(
        self: Any,
        out_dir: Path,
        derived_dir: Path,
        warn_unmatched_pct: float,
    ) -> Tuple[Path, Path]:
        """[REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_territory_profiles.parquet and ASCII Stage 40 report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_overture_territory_profiles.parquet"
        report_txt = reports_dir / "01_report_overture_territory_profiles.txt"

        audit_sql = (
            "SELECT country_iso2, region_scope, language_zone, source_dataset, n_addresses, "
            "pct_unit, pct_unit_floor_decoded, pct_unit_excluded, pct_unit_unmatched, "
            "pct_street_eszett, pct_street_bilingual_dash, has_unit_3d_signal, postcode_regex_dominant "
            "FROM out_ov_address_profile_by_cell ORDER BY 1, 2, 3, 4"
        )
        addr_rows = self.export_audit_parquet(audit_sql, audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), str(r[3]), f"{int(r[4]):,}",
                f"{float(r[5]):.2f}%", f"{float(r[6]):.2f}%", f"{float(r[7]):.2f}%",
                f"{float(r[8]):.2f}%", f"{float(r[9]):.2f}%", f"{float(r[10]):.2f}%",
                "TRUE" if bool(r[11]) else "FALSE", str(r[12]),
            )
            for r in addr_rows
        ]
        bld_rows = self.conn.execute(
            "SELECT country_iso2, region_scope, SUM(n_buildings)::BIGINT, SUM(n_building_parts)::BIGINT, "
            "SUM(n_total_entities)::BIGINT, ROUND(SUM(pct_height * n_total_entities) / NULLIF(SUM(n_total_entities), 0), 2), "
            "ROUND(SUM(pct_floors * n_total_entities) / NULLIF(SUM(n_total_entities), 0), 2), "
            "ROUND(MEDIAN(med_floor_height_m) FILTER (WHERE med_floor_height_m IS NOT NULL), 2) "
            "FROM out_ov_building_3d_calibration GROUP BY 1, 2 ORDER BY 1, 2"
        ).fetchall()
        t2_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}", f"{int(r[4]):,}",
                f"{float(r[5] or 0.0):.2f}%", f"{float(r[6] or 0.0):.2f}%",
                f"{float(r[7]):.2f}m" if r[7] is not None else "N/A",
            )
            for r in bld_rows
        ]
        plc_rows = self.conn.execute(
            "SELECT country_iso2, SUM(n_places)::BIGINT, "
            "ROUND(SUM(COALESCE(conf_p50, 0.0) * n_places) / NULLIF(SUM(n_places), 0), 3), "
            "ROUND(SUM(pct_status_null * n_places) / NULLIF(SUM(n_places), 0), 2), "
            "ROUND(SUM(pct_status_open * n_places) / NULLIF(SUM(n_places), 0), 2), "
            "ROUND(SUM(pct_status_closed * n_places) / NULLIF(SUM(n_places), 0), 2) "
            "FROM out_ov_places_quality_calibration GROUP BY 1 ORDER BY 1"
        ).fetchall()
        t3_rows: List[Tuple[str, ...]] = [
            (str(r[0]), f"{int(r[1]):,}", f"{float(r[2] or 0.0):.3f}", f"{float(r[3] or 0.0):.2f}%", f"{float(r[4] or 0.0):.2f}%", f"{float(r[5] or 0.0):.2f}%")
            for r in plc_rows
        ]

        unm_warn_cells = [r for r in addr_rows if float(r[5]) > 0.0 and float(r[8]) > float(warn_unmatched_pct)]
        max_unm = max((float(r[8]) for r in addr_rows if float(r[5]) > 0.0), default=0.0)
        tot_parts = sum(int(r[3]) for r in bld_rows)
        tot_blds = sum(int(r[2]) for r in bld_rows)
        ch_row = self.conn.execute(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE has_explicit_brand), COUNT(*) FILTER (WHERE is_chain) FROM out_ov_poi_brand_chains"
        ).fetchone() or (0, 0, 0)
        has_cat = bool((self.conn.execute("SELECT COUNT(*) FROM duckdb_tables() WHERE table_name = 'out_ov_poi_brand_catalog_full'").fetchone() or (0,))[0])
        cat_cnt = int((self.conn.execute("SELECT COUNT(*) FROM out_ov_poi_brand_catalog_full").fetchone() or (0,))[0]) if has_cat else 0
        lu_null = next((float(r[3] or 0.0) for r in plc_rows if str(r[0]) == "LU"), None)
        man_p = derived_dir / "profiles_manifest.json"
        man_doc = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else {}
        man_cnt = len(man_doc.get("artifacts", {})) if isinstance(man_doc, dict) else 0
        csv_cnt = len(man_doc.get("derived_csvs", {})) if isinstance(man_doc, dict) else 0

        t4_rows: List[Tuple[str, ...]] = [
            ("PROBE_UNIT_UNMATCHED_RATE", f"warn_cells={len(unm_warn_cells)} | max_unmatched={max_unm:.2f}% | thresh={warn_unmatched_pct:.2f}%", "WARN" if unm_warn_cells else "OK"),
            ("PROBE_BUILDING_PART_INCLUSION", f"n_buildings={tot_blds:,} | n_building_parts={tot_parts:,}", "OK"),
            ("PROBE_POI_BRAND_CHAINS", f"catalog_full={cat_cnt:,} | chains_tbl={int(ch_row[0]):,} | explicit={int(ch_row[1]):,} | chains={int(ch_row[2]):,}", "OK"),
            ("PROBE_LU_OPERATING_STATUS_NULL", f"lu_pct_status_null={f'{lu_null:.2f}%' if lu_null is not None else 'N/A'}", "OK"),
            ("PROBE_PROFILES_MANIFEST", f"manifest={man_p.name} | artifacts={man_cnt}/6 | derived_csvs={csv_cnt}/4", "OK" if man_cnt == 6 and csv_cnt == 4 else "WARN"),
        ]
        t1_s = format_ascii_table(("Country", "Region", "Lang", "Source", "N_Addr", "Pct_Unit", "Pct_Dec", "Pct_Excl", "Pct_Unm", "Pct_ß", "Pct_Dash", "Unit3D", "PC_Dom"), t1_rows or [("-",) * 13])
        t2_s = format_ascii_table(("Country", "Region", "N_Bld", "N_Part", "N_Total", "Pct_H", "Pct_Fl", "Med_FH"), t2_rows or [("-",) * 8])
        t3_s = format_ascii_table(("Country", "N_Places", "Conf_P50", "Pct_Null", "Pct_Open", "Pct_Closed"), t3_rows or [("-",) * 6])
        t4_s = format_ascii_table(("Blindspot Probe", "Diagnostic Metric", "Status"), t4_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 115,
                "REPORT 01 — OVERTURE STAGE 40 TERRITORY PROFILER (ADDRESSES, 3D + BUILDING_PART, POI CHAINS & PLACES)",
                "=" * 115, "",
                "--- TABLE 1: ADDRESS & UNIT 3D SIGNAL PROFILES BY TERRITORY CELL ---", t1_s, "",
                "--- TABLE 2: BUILDING 3D & BUILDING_PART CALIBRATION (ARBITRAGE 4A) ---", t2_s, "",
                "--- TABLE 3: PLACES QUALITY & OPERATING STATUS BY COUNTRY ---", t3_s, "",
                "--- TABLE 4: STAGE 40 TERRITORY PROFILER BLINDSPOT PROBES ---", t4_s, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
