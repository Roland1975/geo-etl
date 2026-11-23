# tools/mixins/build_transit_baseline/mixin_gtfs_pruner.py

from datetime import datetime
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, Optional
import zipfile
import duckdb

logger = logging.getLogger(__name__)


class GtfsPrunerMixin:
    """[REG-GEN-DAT-01] & [GLOBAL-ARC-27] GTFS archive extraction, date pruning, and calendar patching mixin."""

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
    ) -> None:
        dest_dir = out_dir if out_dir is not None else op_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
        gtfs_date, weekday = dt.strftime("%Y%m%d"), dt.strftime("%A").lower()
        prune_wkt = str(config["global.gtfs_prune_polygon_wkt"])
        min_stops = int(config["global.gtfs_min_stops_per_trip"])
        patch_start = str(config["global.gtfs_calendar_patch_start_date"])
        patch_end = str(config["global.gtfs_calendar_patch_end_date"])
        cal_exists = (op_dir / "calendar.txt").exists()
        dates_exists = (op_dir / "calendar_dates.txt").exists()
        if not cal_exists and not dates_exists:
            return

        q_parts = []
        if cal_exists:
            q_parts.append(
                f"SELECT service_id FROM read_csv_auto('{op_dir}/calendar.txt', ALL_VARCHAR=TRUE) "
                f"WHERE start_date <= '{gtfs_date}' AND end_date >= '{gtfs_date}' AND {weekday} = '1'"
            )
        if dates_exists:
            q_parts.append(
                f"SELECT service_id FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE) "
                f"WHERE date = '{gtfs_date}' AND exception_type = '1'"
            )
        u_sql = " UNION ".join(q_parts)
        if dates_exists:
            u_sql = (
                f"({u_sql}) EXCEPT SELECT service_id "
                f"FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE) "
                f"WHERE date = '{gtfs_date}' AND exception_type = '2'"
            )
        conn.execute(f"CREATE OR REPLACE TEMP TABLE active_services AS {u_sql}")

        if (op_dir / "stops.txt").exists():
            conn.execute(
                f"CREATE OR REPLACE TEMP TABLE valid_stops AS "
                f"SELECT * FROM read_csv_auto('{op_dir}/stops.txt', ALL_VARCHAR=TRUE) "
                f"WHERE ST_Within(ST_Point(TRY_CAST(stop_lon AS DOUBLE), TRY_CAST(stop_lat AS DOUBLE)), "
                f"ST_GeomFromText('{prune_wkt}'))"
            )
            conn.execute(f"COPY (SELECT * FROM valid_stops) TO '{dest_dir}/stops.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

        has_valid_trips = False
        if (op_dir / "stop_times.txt").exists() and (op_dir / "trips.txt").exists():
            conn.execute(
                f"CREATE OR REPLACE TEMP TABLE valid_trips AS "
                f"SELECT st.trip_id FROM read_csv_auto('{op_dir}/stop_times.txt', ALL_VARCHAR=TRUE) st "
                f"JOIN read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) t ON st.trip_id = t.trip_id "
                f"JOIN active_services a ON t.service_id = a.service_id "
                f"JOIN valid_stops s ON st.stop_id = s.stop_id GROUP BY st.trip_id HAVING COUNT(*) >= {min_stops}"
            )
            res_v = conn.execute("SELECT COUNT(*) FROM valid_trips").fetchone()
            if res_v and res_v[0] > 0:
                has_valid_trips = True
                conn.execute(
                    f"COPY (SELECT src.* FROM read_csv_auto('{op_dir}/stop_times.txt', ALL_VARCHAR=TRUE) src "
                    f"JOIN valid_trips vt ON src.trip_id = vt.trip_id "
                    f"JOIN valid_stops vs ON src.stop_id = vs.stop_id) "
                    f"TO '{dest_dir}/stop_times.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
                )
                conn.execute(
                    f"COPY (SELECT src.* FROM read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) src "
                    f"JOIN valid_trips vt ON src.trip_id = vt.trip_id) "
                    f"TO '{dest_dir}/trips.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
                )
        if has_valid_trips:
            conn.execute(
                f"COPY (SELECT DISTINCT t.service_id, '1' AS monday, '1' AS tuesday, '1' AS wednesday, "
                f"'1' AS thursday, '1' AS friday, '1' AS saturday, '1' AS sunday, "
                f"'{patch_start}' AS start_date, '{patch_end}' AS end_date "
                f"FROM read_csv_auto('{dest_dir}/trips.txt', ALL_VARCHAR=TRUE) t) "
                f"TO '{dest_dir}/calendar.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
            )
        if dates_exists:
            conn.execute(
                f"COPY (SELECT * FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE) LIMIT 0) "
                f"TO '{dest_dir}/calendar_dates.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')"
            )