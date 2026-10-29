# tools/build_transit_baseline.py
# VERSION ID: 09

import logging
from pathlib import Path
import sys
from typing import Any, Dict, List

sys.path.append(str(Path(__file__).parent.parent))

from config.settings import CONFIG
from core.engine import get_duckdb_connection
from tools.gtfs_pruner import _prune_and_patch_gtfs, _unzip_and_set_permissions

logger = logging.getLogger(__name__)

__all__ = [
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline",
]


def _extract_gtfs_parquets(config: Dict[str, Any], baseline_dir: Path) -> None:
    logger.info(f"Extracting Multi-Operator National GTFS Parquets to {baseline_dir.as_posix()}...")
    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    rt_map = config["global.transit_route_types"]

    stop_cases = " ".join([f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['stop_label']}'" for k, v in rt_map.items()])
    route_cases = " ".join([f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['route_label']}'" for k, v in rt_map.items()])
    stops_queries: List[str] = []
    routes_queries: List[str] = []

    try:
        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        for operator_name, folder_name in folders.items():
            op_dir = base_dir / folder_name
            if not op_dir.exists() or not op_dir.is_dir():
                raise FileNotFoundError(f"[GLOBAL-ARC-27] GTFS directory missing for operator '{operator_name}': {op_dir}")
            stops_file = op_dir / "stops.txt"
            if not stops_file.exists():
                raise FileNotFoundError(f"[GLOBAL-ARC-27] Mandatory 'stops.txt' missing for operator '{operator_name}' in {op_dir}")

            desc = conn.execute(f"DESCRIBE SELECT * FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE)").fetchall()
            stop_code_expr = "s.stop_code" if "stop_code" in [r[0] for r in desc] else "NULL"
            def_stop = "stop_rail" if operator_name.upper() == "SNCB" else "stop_bus"
            has_sched = all((op_dir / f).exists() for f in ("stop_times.txt", "trips.txt", "routes.txt"))

            base_sel = (
                f"'{operator_name}_' || s.stop_id AS id, ST_Multi(ST_GeomFromText('POINT(' || s.stop_lon || ' ' || s.stop_lat || ')')) AS geometry, "
                f"'transit' AS theme, 'stop' AS type, 1 AS version, {{'xmin': CAST(s.stop_lon AS DOUBLE), 'ymin': CAST(s.stop_lat AS DOUBLE), "
                f"'xmax': CAST(s.stop_lon AS DOUBLE), 'ymax': CAST(s.stop_lat AS DOUBLE)}} AS bbox, current_timestamp::VARCHAR AS update_time"
            )
            if has_sched:
                stops_queries.append(f"""
                    SELECT {base_sel}, {{'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr},
                           'route_type': COALESCE(m.route_types[1], '{def_stop}'), 'route_types': COALESCE(m.route_types, ['{def_stop}']::VARCHAR[])}} AS misc
                    FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
                    LEFT JOIN (
                        SELECT st.stop_id, list_sort(list(DISTINCT CASE {stop_cases} ELSE '{def_stop}' END)) AS route_types
                        FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', header=true, ALL_VARCHAR=TRUE) st
                        JOIN read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t ON st.trip_id = t.trip_id
                        JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                        GROUP BY st.stop_id
                    ) m ON s.stop_id = m.stop_id
                """)
            else:
                stops_queries.append(f"""
                    SELECT {base_sel}, {{'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr},
                           'route_type': '{def_stop}', 'route_types': ['{def_stop}']::VARCHAR[]}} AS misc
                    FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
                """)

            if all((op_dir / f).exists() for f in ("shapes.txt", "trips.txt", "routes.txt")):
                def_route = "route_rail" if operator_name.upper() == "SNCB" else "route_bus"
                routes_queries.append(f"""
                    SELECT '{operator_name}_' || r.route_id || '_' || s.shape_id AS id, ST_Multi(s.geometry) AS geometry,
                           'transit' AS theme, 'route' AS type, 1 AS version,
                           {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                           current_timestamp::VARCHAR AS update_time,
                           {{'operator': '{operator_name}', 'route_short_name': r.route_short_name, 'route_long_name': r.route_long_name,
                             'route_type': CASE {route_cases} ELSE '{def_route}' END}} AS misc
                    FROM (
                        SELECT shape_id, ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE), TRY_CAST(shape_pt_lat AS DOUBLE)) ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER))) AS geometry
                        FROM read_csv_auto('{op_dir.as_posix()}/shapes.txt', header=true, ALL_VARCHAR=TRUE) GROUP BY shape_id
                    ) s
                    JOIN (
                        SELECT DISTINCT t.shape_id, r.route_id, r.route_short_name, r.route_long_name, r.route_type
                        FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t
                        JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                    ) r ON s.shape_id = r.shape_id
                """)

        for queries, fname, label in ((stops_queries, "transit_stop_baseline.parquet", "Stops"), (routes_queries, "transit_route_baseline.parquet", "Routes")):
            if queries:
                out_file = baseline_dir / fname
                conn.execute(f"COPY (WITH combined AS ({' UNION ALL '.join(queries)}) SELECT * FROM combined) TO '{out_file.as_posix()}' (FORMAT PARQUET)")
                res_cnt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{out_file.as_posix()}')").fetchone()
                logger.info(f"   -> [REG-GTFS-01] Successfully extracted National Multi-GTFS {label} -> \033[1;92m{res_cnt[0] if res_cnt else 0}\033[0m entries.")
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
    logger.info("Transit Baseline completed successfully.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    build_baseline(CONFIG)