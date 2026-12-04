# core/mixins/overture_build_division_store/mixin_overture_division_audit.py

import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Tuple
import duckdb
import pyarrow as pa

from core.utils.utils_stats import format_ascii_table

_ALLOWED_LANGUAGE_ZONES = {"*", "FR", "NL", "DE", "FR_NL", "FR_DE_LB"}
_COUNTRY_ISO2_RE = re.compile(r"^\*|[A-Z]{2}$")


class OvertureDivisionAuditMixin:
    """
    [REG-DL-01], [REG-DL-02], [REG-DL-03] & [GLOBAL-ARC-43]
    Loads all multi-country division_levels_cfg.csv rules (zero TOI filter), writes
    divisions_manifest.json atomically and emits Stage 30 OVERTURE division audit reports.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def resolve_overture_division_level_specs(config: Dict[str, Any]) -> List[Tuple[int, str, str]]:
        """[REG-DL-01] & [GLOBAL-ARC-25] Resolves sorted (hierarchy_level, level_slug, output_filename) specs."""
        raw_path = str(config["overture_build_division_store.division_levels_cfg_csv"]).strip()
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if fallback_path.exists():
                csv_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] [REG-DL-01] Missing division_levels_cfg.csv: '{csv_path.as_posix()}'."
                )
        specs_by_lvl: Dict[int, Tuple[int, str, str]] = {}
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        for row in csv.DictReader(lines):
            if row["enabled"].strip().lower() != "true":
                continue
            lvl = int(row["hierarchy_level"].strip())
            specs_by_lvl[lvl] = (lvl, row["level_slug"].strip(), row["output_filename"].strip())
        return [specs_by_lvl[k] for k in sorted(specs_by_lvl)]

    def load_all_division_levels_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """[REG-DL-01] [REG-DL-03] Loads 100% of division_levels_cfg.csv into DuckDB without active_countries filtering."""
        raw_path = str(self.config["overture_build_division_store.division_levels_cfg_csv"]).strip()
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if fallback_path.exists():
                csv_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] [REG-DL-01] Missing division_levels_cfg.csv: '{csv_path.as_posix()}'."
                )
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        reader = csv.DictReader(lines)
        fieldnames = list(reader.fieldnames or [])
        if not fieldnames or "language_zone" not in fieldnames or "match_names_pipe" not in fieldnames:
            raise ValueError(
                f"[GLOBAL-ARC-30] [REG-DL-01] division_levels_cfg.csv missing required columns (language_zone/match_names_pipe): {fieldnames}"
            )
        rows_by_pk: Dict[str, Dict[str, str]] = {}
        cols_data: Dict[str, List[str]] = {c: [] for c in fieldnames}
        for idx, raw_row in enumerate(reader, start=1):
            cleaned: Dict[str, str] = {}
            for col in fieldnames:
                val = raw_row[col]
                if val is None or not str(val).strip():
                    raise ValueError(
                        f"[GLOBAL-ARC-30] [REG-DL-01] Empty cell in division_levels_cfg.csv row {idx} col '{col}'."
                    )
                cleaned[col] = str(val).strip()
            pk = cleaned["rule_id"]
            if pk in rows_by_pk:
                raise ValueError(f"[GLOBAL-ARC-30] [REG-DL-01] Duplicate rule_id '{pk}' in division_levels_cfg.csv.")
            if not _COUNTRY_ISO2_RE.fullmatch(cleaned["country_iso2"]):
                raise ValueError(
                    f"[GLOBAL-ARC-30] [REG-DL-01] Invalid country_iso2 '{cleaned['country_iso2']}' in rule '{pk}'."
                )
            if cleaned["language_zone"] not in _ALLOWED_LANGUAGE_ZONES:
                raise ValueError(
                    f"[GLOBAL-ARC-30] [REG-DL-01] Invalid language_zone '{cleaned['language_zone']}' in rule '{pk}'."
                )
            if cleaned["enabled"].lower() not in ("true", "false"):
                raise ValueError(
                    f"[GLOBAL-ARC-30] [REG-DL-01] Invalid enabled boolean '{cleaned['enabled']}' in rule '{pk}'."
                )
            rows_by_pk[pk] = cleaned
            for col in fieldnames:
                cols_data[col].append(cleaned[col])
        if not rows_by_pk:
            raise ValueError("[GLOBAL-ARC-30] [REG-DL-01] division_levels_cfg.csv contains zero rules.")
        arrow_tbl = pa.Table.from_pydict({c: pa.array(v, type=pa.string()) for c, v in cols_data.items()})
        tmp_view = "tmp_arrow_cfg_overture_division_levels"
        self.conn.register(tmp_view, arrow_tbl)
        try:
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_cfg_overture_division_levels AS SELECT * FROM {tmp_view}")
        finally:
            self.conn.unregister(tmp_view)
        return rows_by_pk

    @staticmethod
    def write_divisions_manifest_atomic(
        derived_dir: Path,
        release: str,
        dataset: str,
        files_meta: List[Tuple[str, Path, int]],
    ) -> Path:
        """[REG-DL-03] Computes SHA-256 checksums and atomically writes divisions_manifest.json."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        entries: Dict[str, Dict[str, Any]] = {}
        for key, fpath, row_count in files_meta:
            sha256 = ""
            size_bytes = 0
            if fpath.is_file():
                h = hashlib.sha256()
                with fpath.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                sha256 = h.hexdigest()
                size_bytes = fpath.stat().st_size
            entries[key] = {
                "filename": fpath.name,
                "row_count": int(row_count),
                "size_bytes": int(size_bytes),
                "sha256": sha256,
            }
        payload = {
            "manifest_schema": "overture_divisions_v1",
            "release": release,
            "dataset": dataset,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "artifacts": entries,
        }
        manifest_path = derived_dir / "divisions_manifest.json"
        tmp_path = derived_dir / ".divisions_manifest.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, manifest_path)
        return manifest_path

    def generate_overture_division_audit_report(self: Any, out_dir: Path, derived_dir: Path) -> Tuple[Path, Path]:
        """[REG-DL-01] [REG-DL-02] [REG-DL-03] [TOOL-AUDIT-00] Emits audit_overture_divisions.parquet and ASCII report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_overture_divisions.parquet"
        report_txt = reports_dir / "01_report_overture_division_store.txt"

        breakdown_sql = (
            "SELECT COALESCE(country, '-') AS country, COALESCE(region, '-') AS region, "
            "COALESCE(language_zone, '-') AS language_zone, hierarchy_level, subtype, "
            "COUNT(*)::BIGINT AS total_divs, "
            "COUNT(*) FILTER (WHERE COALESCE(has_area_poly, FALSE))::BIGINT AS with_polygon, "
            "COUNT(*) FILTER (WHERE NOT COALESCE(has_area_poly, FALSE))::BIGINT AS point_buffered, "
            "ROUND(COALESCE(MIN(ST_Area(geometry)) / 1000000.0, 0.0), 4)::DOUBLE AS min_area_km2, "
            "ROUND(COALESCE(MAX(ST_Area(geometry)) / 1000000.0, 0.0), 4)::DOUBLE AS max_area_km2, "
            "FIRST(COALESCE(name_local, name, '-')) AS sample_local "
            "FROM tmp_reconciled_divisions GROUP BY 1, 2, 3, 4, 5 ORDER BY 1, 2, 3, 4, 5"
        )
        reg_rows = self.export_audit_parquet(breakdown_sql, audit_pq)
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), f"L{int(r[3])}", str(r[4]),
                f"{int(r[5]):,}", f"{int(r[6]):,}", f"{int(r[7]):,}",
                f"{float(r[8]):.4f}", f"{float(r[9]):.4f}", str(r[10]),
            )
            for r in reg_rows
        ]
        env_rows = self.conn.execute(
            "SELECT country_iso2, division_id, ROUND(area_km2, 2) FROM tmp_country_envelopes ORDER BY country_iso2 ASC"
        ).fetchall()
        t2_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{float(r[2]):,.2f}") for r in env_rows]

        probe_q = (
            "SELECT "
            "COUNT(*) FILTER (WHERE country = 'LU' AND hierarchy_level = 4 AND subtype = 'county'), "
            "COUNT(*) FILTER (WHERE country = 'LU' AND hierarchy_level = 4 AND subtype != 'county'), "
            "COUNT(*) FILTER (WHERE region = 'BE-WAL' AND language_zone = 'DE'), "
            "COUNT(*) FILTER (WHERE language_zone = 'FR' AND strpos(COALESCE(name, ''), ' - ') > 0 "
            "AND NOT EXISTS (SELECT 1 FROM tmp_div_nodes n WHERE n.division_id = tmp_reconciled_divisions.division_id AND n.name_fr IS NOT NULL) "
            "AND NOT EXISTS (SELECT 1 FROM tmp_div_areas a WHERE a.division_id = tmp_reconciled_divisions.division_id AND a.name_fr IS NOT NULL) "
            "AND COALESCE(name_fr, '') != COALESCE(name, '')), "
            "COUNT(*) FILTER (WHERE hierarchy_level BETWEEN 2 AND 5 AND (parent_division_id IS NULL OR TRIM(parent_division_id) = '')), "
            "COUNT(*) FILTER (WHERE hierarchy_level BETWEEN 2 AND 5 AND parent_division_id IS NOT NULL AND TRIM(parent_division_id) != '' "
            "AND NOT EXISTS (SELECT 1 FROM tmp_reconciled_divisions p WHERE p.division_id = tmp_reconciled_divisions.parent_division_id)) "
            "FROM tmp_reconciled_divisions"
        )
        p_row = self.conn.execute(probe_q).fetchone() or (0, 0, 0, 0, 0, 0)
        lu_cnt, lu_bad, ost_cnt, fr_split, orphans, dangling = (int(p_row[i]) for i in range(6))
        env_countries = ",".join(str(r[0]) for r in env_rows) if env_rows else "NONE"
        t3_rows: List[Tuple[str, ...]] = [
            ("PROBE_L4_LU_COUNTIES", f"lu_l4_counties={lu_cnt} | lu_l4_non_county={lu_bad}", "OK" if lu_bad == 0 else "WARN"),
            ("PROBE_OSTBELGIEN_DE", f"be_wal_de_divisions={ost_cnt}", "OK"),
            ("PROBE_NO_FR_DASH_SPLIT", f"fr_dash_split_violations={fr_split}", "OK" if fr_split == 0 else "FAIL"),
            ("PROBE_ORPHAN_PARENTS", f"missing_parent={orphans} | dangling_parent={dangling}", "OK" if (orphans == 0 and dangling == 0) else "WARN"),
            ("PROBE_COUNTRY_ENVELOPES", f"envelopes={len(env_rows)} | countries={env_countries} | dir={derived_dir.as_posix()}", "OK" if len(env_rows) > 0 else "WARN"),
        ]
        t1_str = format_ascii_table(
            ("Country", "Region", "Lang_Zone", "Lvl", "Subtype", "Total", "Poly", "Pt_Buf", "Min_km2", "Max_km2", "Sample_Local"),
            t1_rows or [("-", "-", "-", "-", "-", "0", "0", "0", "0.0000", "0.0000", "-")],
        )
        t2_str = format_ascii_table(("Country_ISO2", "Division_ID", "Area_km2"), t2_rows or [("-", "-", "0.00")])
        t3_str = format_ascii_table(("Blindspot Probe", "Diagnostic Metric", "Status"), t3_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 115,
                "REPORT 01 — OVERTURE STAGE 30 DIVISION STORE, LANGUAGE ZONES & COUNTRY ENVELOPES",
                "=" * 115, "",
                "--- TABLE 1: MULTI-COUNTRY BREAKDOWN (COUNTRY x REGION x LANG_ZONE x LEVEL x SUBTYPE) ---", t1_str, "",
                "--- TABLE 2: SOVEREIGN COUNTRY ENVELOPES (IS_LAND=TRUE, EPSG:3035) ---", t2_str, "",
                "--- TABLE 3: TOPOLOGY, LINGUISTIC & ENVELOPE BLINDSPOT PROBES ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
