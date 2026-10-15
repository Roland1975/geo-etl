# tools/gtfs_pruner.py
# VERSION ID: 01

import os
import logging
import zipfile
import duckdb
from datetime import datetime
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)


def _unzip_and_set_permissions(base_dir: Path, folders: Dict[str, str]) -> None:
    """
    Unzips GTFS archives and sets 755 permissions to ensure Valhalla's internal
    user can read the extracted contents.
    [GLOBAL-ARC-27] Fail-Fast if the required archive and directory are both missing.
    """
    logger.info("   -> Extracting GTFS archives and applying 755 permissions...")
    for operator_name, folder_name in folders.items():
        zip_path = base_dir / f"{folder_name}.zip"
        extract_dir = base_dir / folder_name

        if zip_path.exists():
            logger.info(f"      Unzipping {zip_path.name} to {extract_dir.name}...")
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zip_ref:
                zip_ref.extractall(extract_dir)
        elif not extract_dir.exists():
            error_msg = (
                f"[GLOBAL-ARC-27] Missing GTFS source for '{operator_name}'. "
                f"Neither '{zip_path.name}' nor '{extract_dir.name}/' found in {base_dir}."
            )
            logger.error(error_msg)
            raise FileNotFoundError(error_msg)

    for root, dirs, files in os.walk(base_dir):
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o755)


def _prune_and_patch_gtfs(op_dir: Path, conn: duckdb.DuckDBPyConnection, ref_date_str: str) -> None:
    """
    [REG-GEN-DAT-01] Single Date Enforcement & Valhalla Anti-Crash Patch.
    Prunes stop_times.txt and trips.txt to the strict reference date utilizing CTEs (Anti-OOM).
    Applies rigorous spatial polygon filtering via TRY_CAST to tolerate corrupted coords,
    removes trips with < 2 stops, and enforces a universal mock calendar explicitly omitting CSV quotes.
    """
    dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
    gtfs_date = dt.strftime("%Y%m%d")
    weekday = dt.strftime("%A").lower()

    logger.info(
        f"      [REG-GEN-DAT-01] Pruning {op_dir.name} GTFS to reference date: {ref_date_str} ({weekday}) "
        f"and applying rigorous national spatial clip..."
    )

    cal_exists = (op_dir / "calendar.txt").exists()
    dates_exists = (op_dir / "calendar_dates.txt").exists()

    if not cal_exists and not dates_exists:
        logger.warning(f"      No calendar files found in {op_dir.name}. Cannot prune.")
        return

    active_services_query = []
    if cal_exists:
        active_services_query.append(f"""
            SELECT service_id FROM read_csv_auto('{op_dir}/calendar.txt', ALL_VARCHAR=TRUE)
            WHERE start_date <= '{gtfs_date}' AND end_date >= '{gtfs_date}' AND {weekday} = '1'
        """)
    if dates_exists:
        active_services_query.append(f"""
            SELECT service_id FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE)
            WHERE date = '{gtfs_date}' AND exception_type = '1'
        """)

    union_query = " UNION ".join(active_services_query)
    if dates_exists:
        union_query = f"""
            ({union_query})
            EXCEPT
            SELECT service_id FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE)
            WHERE date = '{gtfs_date}' AND exception_type = '2'
        """

    conn.execute(f"CREATE OR REPLACE TEMP TABLE active_services AS {union_query}")

    belgium_wkt = """POLYGON((
        2.40 51.15, 2.50 50.70, 2.90 50.60, 3.30 50.30,
        3.90 49.90, 4.40 49.80, 4.80 49.70, 5.30 49.40,
        5.90 49.40, 6.10 49.90, 6.30 50.10, 6.55 50.35,
        6.30 50.85, 5.95 51.20, 5.10 51.55, 4.80 51.55,
        4.40 51.50, 3.30 51.45, 2.40 51.15
    ))"""

    if (op_dir / "stops.txt").exists():
        conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE valid_stops AS
            SELECT * FROM read_csv_auto('{op_dir}/stops.txt', ALL_VARCHAR=TRUE)
            WHERE ST_Within(
                ST_Point(TRY_CAST(stop_lon AS DOUBLE), TRY_CAST(stop_lat AS DOUBLE)),
                ST_GeomFromText('{belgium_wkt}')
            )
        """)
        conn.execute(f"COPY (SELECT * FROM valid_stops) TO '{op_dir}/stops.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    has_valid_trips = False
    if (op_dir / "stop_times.txt").exists() and (op_dir / "trips.txt").exists():
        conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE valid_trips AS
            WITH valid_stop_times_cte AS (
                SELECT st.trip_id
                FROM read_csv_auto('{op_dir}/stop_times.txt', ALL_VARCHAR=TRUE) st
                JOIN read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) t ON st.trip_id = t.trip_id
                JOIN active_services a ON t.service_id = a.service_id
                JOIN valid_stops s ON st.stop_id = s.stop_id
            )
            SELECT trip_id FROM valid_stop_times_cte
            GROUP BY trip_id HAVING COUNT(*) >= 2
        """)

        res_valid = conn.execute("SELECT COUNT(*) FROM valid_trips").fetchone()
        valid_trips_count = res_valid[0] if res_valid else 0

        if valid_trips_count > 0:
            has_valid_trips = True
            conn.execute(f"""
                COPY (
                    SELECT st.* FROM read_csv_auto('{op_dir}/stop_times.txt', ALL_VARCHAR=TRUE) st
                    JOIN valid_trips vt ON st.trip_id = vt.trip_id
                ) TO '{op_dir}/stop_times.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')
            """)
            conn.execute(f"""
                COPY (
                    SELECT t.* FROM read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) t
                    JOIN valid_trips vt ON t.trip_id = vt.trip_id
                ) TO '{op_dir}/trips.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')
            """)
        else:
            logger.warning(f"      [REG-GEN-DAT-01] Pruning resulted in 0 valid trips for {op_dir.name}.")

    if has_valid_trips:
        logger.info(f"      [REG-GEN-DAT-01] Applying Universal Calendar Patch to {op_dir.name}/calendar.txt for Valhalla...")
        conn.execute(f"""
            COPY (
                SELECT DISTINCT t.service_id,
                       '1' AS monday, '1' AS tuesday, '1' AS wednesday,
                       '1' AS thursday, '1' AS friday, '1' AS saturday, '1' AS sunday,
                       '20250101' AS start_date,
                       '20301231' AS end_date
                FROM read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) t
            ) TO '{op_dir}/calendar.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')
        """)
    else:
        logger.warning(f"      Skipping Calendar Patch for {op_dir.name} due to empty valid trips.")

    if dates_exists:
        conn.execute(f"""
            COPY (
                SELECT * FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE) LIMIT 0
            ) TO '{op_dir}/calendar_dates.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')
        """)