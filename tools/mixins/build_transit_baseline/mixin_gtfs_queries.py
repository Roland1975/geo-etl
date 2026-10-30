# tools/mixins/build_transit_baseline/mixin_gtfs_queries.py
# VERSION ID: 02

from pathlib import Path
from typing import Optional
import duckdb


class GtfsQueriesMixin:
    """[REG-GTFS-01] & [GLOBAL-ARC-31] Operator-prefixed DuckDB SQL projections for GTFS stops and routes."""

    @staticmethod
    def build_operator_stop_query(
        conn: duckdb.DuckDBPyConnection,
        operator_name: str,
        op_dir: Path,
        stop_cases: str,
    ) -> str:
        stops_file = op_dir / "stops.txt"
        if not stops_file.exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Mandatory 'stops.txt' missing for '{operator_name}' in {op_dir}"
            )
        desc = conn.execute(
            f"DESCRIBE SELECT * FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE)"
        ).fetchall()
        stop_code_expr = "s.stop_code" if "stop_code" in [r[0] for r in desc] else "NULL"
        def_stop = "stop_rail" if operator_name.upper() == "SNCB" else "stop_bus"
        has_sched = all((op_dir / f).exists() for f in ("stop_times.txt", "trips.txt", "routes.txt"))

        base_sel = (
            f"'{operator_name}_' || s.stop_id AS id, "
            f"ST_Multi(ST_GeomFromText('POINT(' || s.stop_lon || ' ' || s.stop_lat || ')')) AS geometry, "
            f"'transit' AS theme, 'stop' AS type, 1 AS version, "
            f"{{'xmin': CAST(s.stop_lon AS DOUBLE), 'ymin': CAST(s.stop_lat AS DOUBLE), "
            f"'xmax': CAST(s.stop_lon AS DOUBLE), 'ymax': CAST(s.stop_lat AS DOUBLE)}} AS bbox, "
            f"current_timestamp::VARCHAR AS update_time"
        )
        if has_sched:
            return f"""
                SELECT {base_sel}, {{
                    'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr},
                    'route_type': COALESCE(m.route_types[1], '{def_stop}'),
                    'route_types': COALESCE(m.route_types, ['{def_stop}']::VARCHAR[])
                }} AS misc
                FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
                LEFT JOIN (
                    SELECT st.stop_id,
                           list_sort(list(DISTINCT CASE {stop_cases} ELSE '{def_stop}' END)) AS route_types
                    FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', header=true, ALL_VARCHAR=TRUE) st
                    JOIN read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t
                      ON st.trip_id = t.trip_id
                    JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r
                      ON t.route_id = r.route_id
                    GROUP BY st.stop_id
                ) m ON s.stop_id = m.stop_id
            """
        return f"""
            SELECT {base_sel}, {{
                'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr},
                'route_type': '{def_stop}', 'route_types': ['{def_stop}']::VARCHAR[]
            }} AS misc
            FROM read_csv_auto('{stops_file.as_posix()}', header=true, ALL_VARCHAR=TRUE) s
        """

    @staticmethod
    def build_operator_route_query(
        operator_name: str, op_dir: Path, route_cases: str
    ) -> Optional[str]:
        def_route = "route_rail" if operator_name.upper() == "SNCB" else "route_bus"
        if all((op_dir / f).exists() for f in ("shapes.txt", "trips.txt", "routes.txt")):
            return f"""
                SELECT '{operator_name}_' || r.route_id || '_' || s.shape_id AS id,
                       ST_Multi(s.geometry) AS geometry, 'transit' AS theme, 'route' AS type, 1 AS version,
                       {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry),
                         'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                       current_timestamp::VARCHAR AS update_time,
                       {{'operator': '{operator_name}', 'route_short_name': r.route_short_name,
                         'route_long_name': r.route_long_name,
                         'route_type': CASE {route_cases} ELSE '{def_route}' END}} AS misc
                FROM (
                    SELECT shape_id,
                           ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE), TRY_CAST(shape_pt_lat AS DOUBLE))
                           ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER))) AS geometry
                    FROM read_csv_auto('{op_dir.as_posix()}/shapes.txt', header=true, ALL_VARCHAR=TRUE) GROUP BY shape_id
                ) s
                JOIN (
                    SELECT DISTINCT t.shape_id, r.route_id, r.route_short_name, r.route_long_name, r.route_type
                    FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) t
                    JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON t.route_id = r.route_id
                ) r ON s.shape_id = r.shape_id
            """
        if all((op_dir / f).exists() for f in ("stop_times.txt", "stops.txt", "trips.txt", "routes.txt")):
            return f"""
                SELECT '{operator_name}_' || r.route_id AS id,
                       ST_Multi(s.geometry) AS geometry, 'transit' AS theme, 'route' AS type, 1 AS version,
                       {{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry),
                         'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox,
                       current_timestamp::VARCHAR AS update_time,
                       {{'operator': '{operator_name}', 'route_short_name': r.route_short_name,
                         'route_long_name': r.route_long_name,
                         'route_type': CASE {route_cases} ELSE '{def_route}' END}} AS misc
                FROM (
                    SELECT FIRST(t.route_id) AS route_id,
                           ST_MakeLine(list(ST_Point(TRY_CAST(st_s.stop_lon AS DOUBLE), TRY_CAST(st_s.stop_lat AS DOUBLE))
                           ORDER BY TRY_CAST(st.stop_sequence AS INTEGER))) AS geometry
                    FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', header=true, ALL_VARCHAR=TRUE) st
                    JOIN read_csv_auto('{op_dir.as_posix()}/stops.txt', header=true, ALL_VARCHAR=TRUE) st_s ON st.stop_id = st_s.stop_id
                    JOIN (
                        SELECT route_id, FIRST(trip_id) AS rep_trip_id
                        FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', header=true, ALL_VARCHAR=TRUE) GROUP BY route_id
                    ) t ON st.trip_id = t.rep_trip_id
                    GROUP BY st.trip_id HAVING COUNT(*) >= 2
                ) s
                JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', header=true, ALL_VARCHAR=TRUE) r ON s.route_id = r.route_id
            """
        return None