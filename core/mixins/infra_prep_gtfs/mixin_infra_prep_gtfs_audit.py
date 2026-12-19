# core/mixins/infra_prep_gtfs/mixin_infra_prep_gtfs_audit.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple
import zipfile
import duckdb

from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)
_WINDOW_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$")


class InfraPrepGtfsAuditMixin:
    """[REG-GEN-DAT-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Atomic manifest writer and ASCII reporter for infra_prep_gtfs."""

    @staticmethod
    def write_gtfs_patched_manifest_atomic(
        patched_dir: Path,
        gtfs_bundle_hash: str,
        profile_id: str,
        ref_date: str,
        stop_times_window: str,
        source_dir: str,
        operators: List[str],
        operators_resolved: List[Dict[str, Any]],
        producer_run_id: str,
    ) -> Path:
        manifest_path = patched_dir / "gtfs_patched_manifest.json"
        doc: Dict[str, Any] = {
            "schema_version": "infra_v3",
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "profile_id": profile_id,
            "transit_reference_date": ref_date,
            "stop_times_window": stop_times_window,
            "producer_run_id": producer_run_id,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_dir": source_dir,
            "operators": sorted(operators),
            "operators_resolved": operators_resolved,
        }
        tmp_path = patched_dir / f".gtfs_patched_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_prep_gtfs_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_prep_gtfs.txt"
        ops_res = list(summary["operators_resolved"])
        fb_cnt = sum(1 for o in ops_res if bool(o["used_fallback"]))
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("gtfs_bundle_hash", str(summary["gtfs_bundle_hash"])),
            ("profile_id", str(summary["profile_id"])),
            ("transit_reference_date", str(summary["transit_reference_date"])),
            ("stop_times_window", str(summary["stop_times_window"])),
            ("source_dir", str(summary["source_dir"])),
            ("patched_dir", str(summary["patched_dir"])),
            ("operators", ", ".join(summary["operators"])),
            ("fallbacks_used", str(fb_cnt)),
            ("manifest_path", str(summary["manifest_path"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 00: GTFS PRUNING & CALENDAR PATCHING ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path

    @staticmethod
    def _unzip_and_set_permissions(
        base_dir: Path,
        folders: Dict[str, str],
        target_dir: Optional[Path] = None,
    ) -> Path:
        if target_dir is None or target_dir.resolve() == base_dir.resolve():
            logger.error(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Refusing in-place GTFS extraction/chmod inside read-only source directory: {base_dir}")
            raise ValueError(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Refusing in-place GTFS extraction/chmod inside read-only source directory: {base_dir}"
            )
        logger.info("   -> Extracting GTFS archives into isolated staging dir and applying 755 permissions...")
        target_dir.mkdir(parents=True, exist_ok=True)
        for operator_name, folder_name in folders.items():
            zip_path = base_dir / f"{folder_name}.zip"
            src_dir = base_dir / folder_name
            if not src_dir.is_dir() and (base_dir / folder_name.lower()).is_dir():
                src_dir = base_dir / folder_name.lower()
            extract_dir = target_dir / folder_name
            if zip_path.is_file():
                extract_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(zip_path, "r") as zip_ref:
                    zip_ref.extractall(extract_dir)
            elif src_dir.is_dir():
                shutil.copytree(src_dir, extract_dir, dirs_exist_ok=True)
            else:
                logger.error(f"[GLOBAL-ARC-27] Missing GTFS source for '{operator_name}' in {base_dir}.")
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-27] Missing GTFS source for '{operator_name}' in {base_dir}."
                )

        for root, dirs, files in os.walk(target_dir):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o755)
            for f in files:
                os.chmod(os.path.join(root, f), 0o755)
        return target_dir

    @staticmethod
    def _prune_and_patch_gtfs(
        op_dir: Path,
        conn: duckdb.DuckDBPyConnection,
        ref_date_str: str,
        config: Dict[str, Any],
        out_dir: Optional[Path] = None,
        prune_wkt: Optional[str] = None,
        stop_times_window: Optional[str] = None,
    ) -> int:
        dest_dir = out_dir if out_dir is not None else op_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
        gtfs_date, weekday = dt.strftime("%Y%m%d"), dt.strftime("%A").lower()
        active_profile = resolve_active_gtfs_profile(config)
        eff_wkt = prune_wkt if prune_wkt is not None else str(active_profile["polygon_wkt"])
        eff_win = stop_times_window.strip() if stop_times_window is not None else str(active_profile["stop_times_window"]).strip()
        win_filter_st, win_filter_src = "", ""
        if eff_win != "ALL_DAY":
            m_win = _WINDOW_RE.fullmatch(eff_win)
            if not m_win:
                raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid stop_times_window='{eff_win}'")
            s_sec = int(m_win.group(1)) * 3600 + int(m_win.group(2)) * 60
            e_sec = int(m_win.group(3)) * 3600 + int(m_win.group(4)) * 60
            if s_sec >= e_sec:
                raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Inverted stop_times_window='{eff_win}'")
            for alias_p in ("st", "src"):
                t_col = f"COALESCE(NULLIF(TRIM({alias_p}.departure_time), ''), NULLIF(TRIM({alias_p}.arrival_time), ''))"
                t_sec = f"(TRY_CAST(split_part({t_col}, ':', 1) AS INTEGER)*3600 + TRY_CAST(split_part({t_col}, ':', 2) AS INTEGER)*60 + COALESCE(TRY_CAST(split_part({t_col}, ':', 3) AS INTEGER), 0))"
                clause = f" WHERE {t_sec} BETWEEN {s_sec} AND {e_sec}"
                if alias_p == "st":
                    win_filter_st = clause
                else:
                    win_filter_src = clause
        min_stops = int(active_profile["gtfs_min_stops_per_trip"])
        patch_start = str(active_profile["calendar_patch_start_date"])
        patch_end = str(active_profile["calendar_patch_end_date"])
        cal_exists = (op_dir / "calendar.txt").exists()
        dates_exists = (op_dir / "calendar_dates.txt").exists()
        if not cal_exists and not dates_exists:
            return 0

        q_parts, csv_opts = [], "ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"', null_padding=true"
        if cal_exists:
            q_parts.append(
                f"SELECT service_id FROM read_csv_auto('{op_dir}/calendar.txt', {csv_opts}) "
                f"WHERE start_date <= '{gtfs_date}' AND end_date >= '{gtfs_date}' AND {weekday} = '1'"
            )
        if dates_exists:
            q_parts.append(
                f"SELECT service_id FROM read_csv_auto('{op_dir}/calendar_dates.txt', {csv_opts}) "
                f"WHERE date = '{gtfs_date}' AND exception_type = '1'"
            )
        u_sql = " UNION ".join(q_parts)
        if dates_exists:
            u_sql = (
                f"({u_sql}) EXCEPT SELECT service_id "
                f"FROM read_csv_auto('{op_dir}/calendar_dates.txt', {csv_opts}) "
                f"WHERE date = '{gtfs_date}' AND exception_type = '2'"
            )
        conn.execute(f"CREATE OR REPLACE TEMP TABLE active_services AS {u_sql}")

        if (op_dir / "stops.txt").exists():
            conn.execute(
                f"CREATE OR REPLACE TEMP TABLE valid_stops AS "
                f"SELECT * FROM read_csv_auto('{op_dir}/stops.txt', {csv_opts}) "
                f"WHERE ST_Within(ST_Point(TRY_CAST(stop_lon AS DOUBLE), TRY_CAST(stop_lat AS DOUBLE)), "
                f"ST_GeomFromText('{eff_wkt}'))"
            )
            conn.execute(f"COPY (SELECT * FROM valid_stops) TO '{dest_dir}/stops.txt' (FORMAT CSV, HEADER TRUE)")

        valid_trips_cnt = 0
        if (op_dir / "stop_times.txt").exists() and (op_dir / "trips.txt").exists():
            conn.execute(
                f"CREATE OR REPLACE TEMP TABLE valid_trips AS "
                f"SELECT st.trip_id FROM read_csv_auto('{op_dir}/stop_times.txt', {csv_opts}) st "
                f"JOIN read_csv_auto('{op_dir}/trips.txt', {csv_opts}) t ON st.trip_id = t.trip_id "
                f"JOIN active_services a ON t.service_id = a.service_id "
                f"JOIN valid_stops s ON st.stop_id = s.stop_id{win_filter_st} GROUP BY st.trip_id HAVING COUNT(*) >= {min_stops}"
            )
            res_v = conn.execute("SELECT COUNT(*) FROM valid_trips").fetchone()
            valid_trips_cnt = int(res_v[0]) if res_v else 0
            if valid_trips_cnt > 0:
                conn.execute(
                    f"COPY (SELECT src.* FROM read_csv_auto('{op_dir}/stop_times.txt', {csv_opts}) src "
                    f"JOIN valid_trips vt ON src.trip_id = vt.trip_id "
                    f"JOIN valid_stops vs ON src.stop_id = vs.stop_id{win_filter_src}) "
                    f"TO '{dest_dir}/stop_times.txt' (FORMAT CSV, HEADER TRUE)"
                )
                conn.execute(
                    f"COPY (SELECT src.* FROM read_csv_auto('{op_dir}/trips.txt', {csv_opts}) src "
                    f"JOIN valid_trips vt ON src.trip_id = vt.trip_id) "
                    f"TO '{dest_dir}/trips.txt' (FORMAT CSV, HEADER TRUE)"
                )
        if valid_trips_cnt > 0:
            conn.execute(
                f"COPY (SELECT DISTINCT t.service_id, '1' AS monday, '1' AS tuesday, '1' AS wednesday, "
                f"'1' AS thursday, '1' AS friday, '1' AS saturday, '1' AS sunday, "
                f"'{patch_start}' AS start_date, '{patch_end}' AS end_date "
                f"FROM read_csv_auto('{dest_dir}/trips.txt', {csv_opts}) t) "
                f"TO '{dest_dir}/calendar.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
            )
        if dates_exists:
            conn.execute(
                f"COPY (SELECT * FROM read_csv_auto('{op_dir}/calendar_dates.txt', {csv_opts}) LIMIT 0) "
                f"TO '{dest_dir}/calendar_dates.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
            )
        return valid_trips_cnt
