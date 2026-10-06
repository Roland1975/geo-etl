# tools/build_transit_baseline.py
# VERSION ID: 03
import os
import sys
import logging
import zipfile
import duckdb
from datetime import datetime
from pathlib import Path
from typing import Dict, Any

# Enforce local package resolution for standalone tools execution
sys.path.append(str(Path(__file__).parent.parent))

from core.engine import get_duckdb_connection
from config.settings import CONFIG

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
            with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                zip_ref.extractall(extract_dir)
        elif not extract_dir.exists():
            # [GLOBAL-ARC-27] Strict Exception Bubbling & Fail-Fast
            error_msg = f"[GLOBAL-ARC-27] Missing GTFS source for '{operator_name}'. Neither '{zip_path.name}' nor '{extract_dir.name}/' found in {base_dir}."
            logger.error(error_msg)
            raise FileNotFoundError(error_msg)
            
    # Apply chmod 755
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

    logger.info(f"      [REG-GEN-DAT-01] Pruning {op_dir.name} GTFS to reference date: {ref_date_str} ({weekday}) and applying rigorous national spatial clip...")

    cal_exists = (op_dir / "calendar.txt").exists()
    dates_exists = (op_dir / "calendar_dates.txt").exists()

    if not cal_exists and not dates_exists:
        logger.warning(f"      No calendar files found in {op_dir.name}. Cannot prune.")
        return

    # 1. Identify active service_ids for this specific day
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

    # 2. RIGOROUS SPATIAL filtering of stops.txt (Oblique WKT Polygon of Belgium)
    belgium_wkt = """POLYGON((
        2.40 51.15, 2.50 50.70, 2.90 50.60, 3.30 50.30, 
        3.90 49.90, 4.40 49.80, 4.80 49.70, 5.30 49.40, 
        5.90 49.40, 6.10 49.90, 6.30 50.10, 6.55 50.35, 
        6.30 50.85, 5.95 51.20, 5.10 51.55, 4.80 51.55, 
        4.40 51.50, 3.30 51.45, 2.40 51.15
    ))"""

    if (op_dir / "stops.txt").exists():
        # [REG-GEN-DAT-01] TRY_CAST prevents the pipeline from violently crashing on malformed coordinates.
        conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE valid_stops AS 
            SELECT * FROM read_csv_auto('{op_dir}/stops.txt', ALL_VARCHAR=TRUE)
            WHERE ST_Within(
                ST_Point(TRY_CAST(stop_lon AS DOUBLE), TRY_CAST(stop_lat AS DOUBLE)),
                ST_GeomFromText('{belgium_wkt}')
            )
        """)
        # [REG-GEN-DAT-01] Forcing QUOTE '' to respect Valhalla's ultra-strict C++ CSV parsing rules
        conn.execute(f"COPY (SELECT * FROM valid_stops) TO '{op_dir}/stops.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    # 3. Filter stop_times, then trips, ensuring referential integrity via CTE (Anti-OOM)
    has_valid_trips = False
    if (op_dir / "stop_times.txt").exists() and (op_dir / "trips.txt").exists():
        # [GLOBAL-ARC-23] Avoids materializing millions of stop_times in memory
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

    # 4. Universal Valhalla Anti-Crash Patch (calendar.txt)
    # Extracts purely active service_ids left in our clean trips.txt and forces them active 24/7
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
        
    # 5. Nullify calendar_dates.txt to prevent conflict with the universal calendar
    if dates_exists:
        conn.execute(f"""
            COPY (
                SELECT * FROM read_csv_auto('{op_dir}/calendar_dates.txt', ALL_VARCHAR=TRUE) LIMIT 0
            ) TO '{op_dir}/calendar_dates.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')
        """)

def _extract_gtfs_parquets(config: Dict[str, Any], baseline_dir: Path) -> None:
    logger.info(f"Extracting Multi-Operator National GTFS Parquets to {baseline_dir.as_posix()}...")
    
    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    
    stops_queries = []
    routes_queries = []
    
    try:
        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        
        for operator_name, folder_name in folders.items():
            op_dir = base_dir / folder_name
            
            if not op_dir.exists() or not op_dir.is_dir():
                error_msg = f"[GLOBAL-ARC-27] GTFS directory missing for operator '{operator_name}': {op_dir}"
                logger.error(error_msg)
                raise FileNotFoundError(error_msg)

            stops_file_path = op_dir / 'stops.txt'
            if not stops_file_path.exists():
                error_msg = f"[GLOBAL-ARC-27] Mandatory 'stops.txt' missing for operator '{operator_name}' in {op_dir}"
                logger.error(error_msg)
                raise FileNotFoundError(error_msg)

            desc = conn.execute(f"DESCRIBE SELECT * FROM read_csv_auto('{stops_file_path.as_posix()}', header=true, ALL_VARCHAR=TRUE)").fetchall()
            headers = [r[0] for r in desc]
            stop_code_expr = "stop_code" if "stop_code" in headers else "NULL"
            
            # [REG-GTFS-01] Data exported to Parquet is prefixed dynamically
            # Removed the TOI filter. We extract the entire valid pruned national set.
            stops_sql = f"""
                SELECT 
                    '{operator_name}_' || stop_id AS id,
                    ST_GeomFromText('POINT(' || stop_lon || ' ' || stop_lat || ')') AS geometry,
                    'transit' AS theme,
                    'stop' AS type,
                    1 AS version,
                    {{'xmin': CAST(stop_lon AS DOUBLE), 'ymin': CAST(stop_lat AS DOUBLE), 'xmax': CAST(stop_lon AS DOUBLE), 'ymax': CAST(stop_lat AS DOUBLE)}} AS bbox,
                    current_timestamp::VARCHAR AS update_time,
                    {{'operator': '{operator_name}', 'name': stop_name, 'stop_code': {stop_code_expr}}} AS misc
                FROM read_csv_auto('{stops_file_path.as_posix()}', header=true, ALL_VARCHAR=TRUE)
            """
            stops_queries.append(stops_sql)
            
            if (op_dir / 'shapes.txt').exists() and (op_dir / 'trips.txt').exists() and (op_dir / 'routes.txt').exists():
                routes_sql = f"""
                    SELECT 
                        '{operator_name}_' || r.route_id || '_' || s.shape_id AS id,
                        s.geometry,
                        'transit' AS theme,
                        'route' AS type,
                        1 AS version,
                        {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                        current_timestamp::VARCHAR AS update_time,
                        {{'operator': '{operator_name}', 'route_short_name': r.route_short_name, 'route_long_name': r.route_long_name, 'route_type': CAST(r.route_type AS VARCHAR)}} AS misc
                    FROM (
                        SELECT shape_id,
                               ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE), TRY_CAST(shape_pt_lat AS DOUBLE)) ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER))) AS geometry
                        FROM read_csv_auto('{op_dir.as_posix()}/shapes.txt', header=true, ALL_VARCHAR=TRUE)
                        GROUP BY shape_id
                    ) s
                    JOIN (
                        SELECT DISTINCT t.shape_id, r.route_id, r.route_short_name, r.route_long_name, r.route_type
                        FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t
                        JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                    ) r ON s.shape_id = r.shape_id
                """
                routes_queries.append(routes_sql)
        
        if stops_queries:
            stops_file = baseline_dir / "transit_stop_baseline.parquet"
            unified_stops_sql = " UNION ALL ".join(stops_queries)
            conn.execute(f"COPY (WITH combined_stops AS ({unified_stops_sql}) SELECT * FROM combined_stops) TO '{stops_file.as_posix()}' (FORMAT PARQUET)")
            res_stops = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{stops_file.as_posix()}')").fetchone()
            logger.info(f"   -> [REG-GTFS-01] Successfully extracted National Multi-GTFS Stops -> \033[1;92m{res_stops[0] if res_stops else 0}\033[0m entries.")
            
        if routes_queries:
            routes_file = baseline_dir / "transit_route_baseline.parquet"
            unified_routes_sql = " UNION ALL ".join(routes_queries)
            conn.execute(f"""
                COPY (
                    WITH combined_routes AS ({unified_routes_sql}) 
                    SELECT * FROM combined_routes
                ) TO '{routes_file.as_posix()}' (FORMAT PARQUET)
            """)
            res_routes = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{routes_file.as_posix()}')").fetchone()
            logger.info(f"   -> [REG-GTFS-01] Successfully extracted National Multi-GTFS Routes -> \033[1;92m{res_routes[0] if res_routes else 0}\033[0m entries.")

    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}")
        raise e
    finally:
        if 'conn' in locals():
            conn.close()

def build_baseline(config: Dict[str, Any]) -> None:
    logger.info("Starting Transit Baseline Build (Valhalla & GTFS Preparation).")
    
    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    baseline_dir = Path(str(config["global.transit_baseline_dir"]))
    baseline_dir.mkdir(parents=True, exist_ok=True)
    
    _unzip_and_set_permissions(base_dir, folders)

    ref_date = str(config["global.transit_reference_date"])
    
    try:
        conn = get_duckdb_connection(config, context_id="gtfs_patch")
        for operator_name, folder_name in folders.items():
            op_dir = base_dir / folder_name
            if op_dir.exists() and op_dir.is_dir():
                _prune_and_patch_gtfs(op_dir, conn, ref_date)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
        raise e
    finally:
        if 'conn' in locals():
            conn.close()
        
    _extract_gtfs_parquets(config, baseline_dir)
    logger.info("Transit Baseline completed successfully. Parquets generated and Valhalla is ready to build.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='\033[96m%(levelname)s:\033[0m %(message)s')
    build_baseline(CONFIG)