# tools/build_transit_baseline.py
# VERSION ID: 06

import sys
import logging
from pathlib import Path
from typing import Dict, Any

# Enforce local package resolution for standalone tools execution
sys.path.append(str(Path(__file__).parent.parent))

from core.engine import get_duckdb_connection
from config.settings import CONFIG
from tools.gtfs_pruner import _unzip_and_set_permissions, _prune_and_patch_gtfs

logger = logging.getLogger(__name__)

__all__ = [
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline"
]


def _extract_gtfs_parquets(config: Dict[str, Any], baseline_dir: Path) -> None:
    logger.info(f"Extracting Multi-Operator National GTFS Parquets to {baseline_dir.as_posix()}...")

    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    rt_map = config["global.transit_route_types"] if "global.transit_route_types" in config else {
        "0": {"stop_label": "stop_tram", "route_label": "route_tram"},
        "1": {"stop_label": "stop_metro", "route_label": "route_metro"},
        "2": {"stop_label": "stop_rail", "route_label": "route_rail"},
        "3": {"stop_label": "stop_bus", "route_label": "route_bus"}
    }

    stop_case_clauses = " ".join([
        f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['stop_label']}'"
        for k, v in rt_map.items()
    ])
    route_case_clauses = " ".join([
        f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['route_label']}'"
        for k, v in rt_map.items()
    ])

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

            stops_file_path = op_dir / "stops.txt"
            if not stops_file_path.exists():
                error_msg = f"[GLOBAL-ARC-27] Mandatory 'stops.txt' missing for operator '{operator_name}' in {op_dir}"
                logger.error(error_msg)
                raise FileNotFoundError(error_msg)

            desc = conn.execute(
                f"DESCRIBE SELECT * FROM read_csv_auto('{stops_file_path.as_posix()}', header=true, ALL_VARCHAR=TRUE)"
            ).fetchall()
            headers = [r[0] for r in desc]
            stop_code_expr = "s.stop_code" if "stop_code" in headers else "NULL"
            default_stop_label = "stop_rail" if operator_name.upper() == "SNCB" else "stop_bus"

            has_schedule_join = (
                (op_dir / "stop_times.txt").exists()
                and (op_dir / "trips.txt").exists()
                and (op_dir / "routes.txt").exists()
            )

            if has_schedule_join:
                stops_sql = f"""
                    SELECT
                        '{operator_name}_' || s.stop_id AS id,
                        ST_Multi(ST_GeomFromText('POINT(' || s.stop_lon || ' ' || s.stop_lat || ')')) AS geometry,
                        'transit' AS theme,
                        'stop' AS type,
                        1 AS version,
                        {{'xmin': CAST(s.stop_lon AS DOUBLE), 'ymin': CAST(s.stop_lat AS DOUBLE), 'xmax': CAST(s.stop_lon AS DOUBLE), 'ymax': CAST(s.stop_lat AS DOUBLE)}} AS bbox,
                        current_timestamp::VARCHAR AS update_time,
                        {{
                            'operator': '{operator_name}',
                            'name': s.stop_name,
                            'stop_code': {stop_code_expr},
                            'route_type': COALESCE(m.route_types[1], '{default_stop_label}'),
                            'route_types': COALESCE(m.route_types, ['{default_stop_label}']::VARCHAR[])
                        }} AS misc
                    FROM read_csv_auto('{stops_file_path.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
                    LEFT JOIN (
                        SELECT
                            st.stop_id,
                            list_sort(list(DISTINCT CASE {stop_case_clauses} ELSE '{default_stop_label}' END)) AS route_types
                        FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', header=true, ALL_VARCHAR=TRUE) st
                        JOIN read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t ON st.trip_id = t.trip_id
                        JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                        GROUP BY st.stop_id
                    ) m ON s.stop_id = m.stop_id
                """
            else:
                stops_sql = f"""
                    SELECT
                        '{operator_name}_' || s.stop_id AS id,
                        ST_Multi(ST_GeomFromText('POINT(' || s.stop_lon || ' ' || s.stop_lat || ')')) AS geometry,
                        'transit' AS theme,
                        'stop' AS type,
                        1 AS version,
                        {{'xmin': CAST(s.stop_lon AS DOUBLE), 'ymin': CAST(s.stop_lat AS DOUBLE), 'xmax': CAST(s.stop_lon AS DOUBLE), 'ymax': CAST(s.stop_lat AS DOUBLE)}} AS bbox,
                        current_timestamp::VARCHAR AS update_time,
                        {{
                            'operator': '{operator_name}',
                            'name': s.stop_name,
                            'stop_code': {stop_code_expr},
                            'route_type': '{default_stop_label}',
                            'route_types': ['{default_stop_label}']::VARCHAR[]
                        }} AS misc
                    FROM read_csv_auto('{stops_file_path.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
                """
            stops_queries.append(stops_sql)

            if (op_dir / "shapes.txt").exists() and (op_dir / "trips.txt").exists() and (op_dir / "routes.txt").exists():
                default_route_label = "route_rail" if operator_name.upper() == "SNCB" else "route_bus"
                routes_sql = f"""
                    SELECT
                        '{operator_name}_' || r.route_id || '_' || s.shape_id AS id,
                        ST_Multi(s.geometry) AS geometry,
                        'transit' AS theme,
                        'route' AS type,
                        1 AS version,
                        {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                        current_timestamp::VARCHAR AS update_time,
                        {{
                            'operator': '{operator_name}',
                            'route_short_name': r.route_short_name,
                            'route_long_name': r.route_long_name,
                            'route_type': CASE {route_case_clauses} ELSE '{default_route_label}' END
                        }} AS misc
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
            conn.execute(
                f"COPY (WITH combined_stops AS ({unified_stops_sql}) SELECT * FROM combined_stops) "
                f"TO '{stops_file.as_posix()}' (FORMAT PARQUET)"
            )
            res_stops = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{stops_file.as_posix()}')").fetchone()
            logger.info(
                f"   -> [REG-GTFS-01] Successfully extracted National Multi-GTFS Stops -> "
                f"\033[1;92m{res_stops[0] if res_stops else 0}\033[0m entries."
            )

        if routes_queries:
            routes_file = baseline_dir / "transit_route_baseline.parquet"
            unified_routes_sql = " UNION ALL ".join(routes_queries)
            conn.execute(
                f"COPY (WITH combined_routes AS ({unified_routes_sql}) SELECT * FROM combined_routes) "
                f"TO '{routes_file.as_posix()}' (FORMAT PARQUET)"
            )
            res_routes = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{routes_file.as_posix()}')").fetchone()
            logger.info(
                f"   -> [REG-GTFS-01] Successfully extracted National Multi-GTFS Routes -> "
                f"\033[1;92m{res_routes[0] if res_routes else 0}\033[0m entries."
            )

    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}")
        raise e
    finally:
        if "conn" in locals():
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
        for _, folder_name in folders.items():
            op_dir = base_dir / folder_name
            if op_dir.exists() and op_dir.is_dir():
                _prune_and_patch_gtfs(op_dir, conn, ref_date)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
        raise e
    finally:
        if "conn" in locals():
            conn.close()

    _extract_gtfs_parquets(config, baseline_dir)
    logger.info("Transit Baseline completed successfully. Parquets generated and Valhalla is ready to build.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    build_baseline(CONFIG)