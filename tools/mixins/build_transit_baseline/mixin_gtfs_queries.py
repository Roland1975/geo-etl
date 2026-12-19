# tools/mixins/build_transit_baseline/mixin_gtfs_queries.py

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.utils.config.ssot_footprint_preflight import (
    load_gtfs_route_types_cfg as _core_load_gtfs_route_types_cfg,
    load_gtfs_sources_cfg as _core_load_gtfs_sources_cfg,
)


class GtfsQueriesMixin:
    """[REG-GTFS-01] & [GLOBAL-ARC-31] Strict GTFS CSV loaders and operator-prefixed DuckDB SQL projections."""

    @staticmethod
    def load_gtfs_sources_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        return _core_load_gtfs_sources_cfg(config)

    @staticmethod
    def load_gtfs_route_types_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        return _core_load_gtfs_route_types_cfg(config)

    @staticmethod
    def build_operator_stop_query(
        conn: duckdb.DuckDBPyConnection,
        operator_name: str,
        op_dir: Path,
        stop_cases: str,
        id_prefix: str,
        default_stop_label: str,
    ) -> str:
        stops_file = op_dir / "stops.txt"
        if not stops_file.exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Mandatory 'stops.txt' missing for '{operator_name}' in {op_dir}"
            )
        csv_opts = "header=true, ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"', null_padding=true"
        desc = conn.execute(
            f"DESCRIBE SELECT * FROM read_csv_auto('{stops_file.as_posix()}', {csv_opts})"
        ).fetchall()
        stop_code_expr = "s.stop_code" if "stop_code" in [r[0] for r in desc] else "CAST(NULL AS VARCHAR)"
        has_sched = all((op_dir / f).exists() for f in ("stop_times.txt", "trips.txt", "routes.txt"))

        base_sel = (
            f"'{id_prefix}' || s.stop_id AS id, "
            f"ST_Multi(ST_GeomFromText('POINT(' || s.stop_lon || ' ' || s.stop_lat || ')')) AS geometry, "
            f"'transit' AS theme, 'stop' AS type, 1 AS version, "
            f"{{'xmin': CAST(s.stop_lon AS DOUBLE), 'ymin': CAST(s.stop_lat AS DOUBLE), "
            f"'xmax': CAST(s.stop_lon AS DOUBLE), 'ymax': CAST(s.stop_lat AS DOUBLE)}} AS bbox, "
            f"current_timestamp::VARCHAR AS update_time"
        )
        if has_sched:
            return (
                f"SELECT {base_sel}, {{'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr}, "
                f"'route_type': COALESCE(m.route_types[1], '{default_stop_label}'), 'route_types': COALESCE(m.route_types, ['{default_stop_label}']::VARCHAR[])}} AS misc "
                f"FROM read_csv_auto('{stops_file.as_posix()}', {csv_opts}) s LEFT JOIN ("
                f"SELECT st.stop_id, list_sort(list(DISTINCT CASE {stop_cases} ELSE '{default_stop_label}' END)) AS route_types "
                f"FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', {csv_opts}) st "
                f"JOIN read_csv_auto('{op_dir.as_posix()}/trips.txt', {csv_opts}) t ON st.trip_id = t.trip_id "
                f"JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', {csv_opts}) r ON t.route_id = r.route_id GROUP BY st.stop_id"
                f") m ON s.stop_id = m.stop_id"
            )
        return (
            f"SELECT {base_sel}, {{'operator': '{operator_name}', 'name': s.stop_name, 'stop_code': {stop_code_expr}, "
            f"'route_type': '{default_stop_label}', 'route_types': ['{default_stop_label}']::VARCHAR[]}} AS misc "
            f"FROM read_csv_auto('{stops_file.as_posix()}', {csv_opts}) s"
        )

    @staticmethod
    def build_operator_route_query(
        operator_name: str,
        op_dir: Path,
        route_cases: str,
        id_prefix: str,
        default_route_label: str,
        min_stops_per_trip: int,
    ) -> Optional[str]:
        csv_opts = "header=true, ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"', null_padding=true"
        if all((op_dir / f).exists() for f in ("shapes.txt", "trips.txt", "routes.txt")):
            return (
                f"SELECT '{id_prefix}' || r.route_id || '_' || s.shape_id AS id, ST_Multi(s.geometry) AS geometry, 'transit' AS theme, 'route' AS type, 1 AS version, "
                f"{{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox, current_timestamp::VARCHAR AS update_time, "
                f"{{'operator': '{operator_name}', 'route_short_name': r.route_short_name, 'route_long_name': r.route_long_name, 'route_type': CASE {route_cases} ELSE '{default_route_label}' END}} AS misc "
                f"FROM (SELECT shape_id, ST_MakeLine(list(ST_Point(TRY_CAST(shape_pt_lon AS DOUBLE), TRY_CAST(shape_pt_lat AS DOUBLE)) ORDER BY TRY_CAST(shape_pt_sequence AS INTEGER))) AS geometry "
                f"FROM read_csv_auto('{op_dir.as_posix()}/shapes.txt', {csv_opts}) GROUP BY shape_id) s "
                f"JOIN (SELECT DISTINCT t.shape_id, r.route_id, r.route_short_name, r.route_long_name, r.route_type FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', {csv_opts}) t "
                f"JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', {csv_opts}) r ON t.route_id = r.route_id) r ON s.shape_id = r.shape_id"
            )
        if all((op_dir / f).exists() for f in ("stop_times.txt", "stops.txt", "trips.txt", "routes.txt")):
            return (
                f"SELECT '{id_prefix}' || r.route_id AS id, ST_Multi(s.geometry) AS geometry, 'transit' AS theme, 'route' AS type, 1 AS version, "
                f"{{'xmin': ST_XMin(s.geometry), 'ymin': ST_YMin(s.geometry), 'xmax': ST_XMax(s.geometry), 'ymax': ST_YMax(s.geometry)}} AS bbox, current_timestamp::VARCHAR AS update_time, "
                f"{{'operator': '{operator_name}', 'route_short_name': r.route_short_name, 'route_long_name': r.route_long_name, 'route_type': CASE {route_cases} ELSE '{default_route_label}' END}} AS misc "
                f"FROM (SELECT FIRST(t.route_id) AS route_id, ST_MakeLine(list(ST_Point(TRY_CAST(st_s.stop_lon AS DOUBLE), TRY_CAST(st_s.stop_lat AS DOUBLE)) ORDER BY TRY_CAST(st.stop_sequence AS INTEGER))) AS geometry "
                f"FROM read_csv_auto('{op_dir.as_posix()}/stop_times.txt', {csv_opts}) st JOIN read_csv_auto('{op_dir.as_posix()}/stops.txt', {csv_opts}) st_s ON st.stop_id = st_s.stop_id "
                f"JOIN (SELECT route_id, FIRST(trip_id) AS rep_trip_id FROM read_csv_auto('{op_dir.as_posix()}/trips.txt', {csv_opts}) GROUP BY route_id) t ON st.trip_id = t.rep_trip_id "
                f"GROUP BY st.trip_id HAVING COUNT(*) >= {int(min_stops_per_trip)}) s JOIN read_csv_auto('{op_dir.as_posix()}/routes.txt', {csv_opts}) r ON s.route_id = r.route_id"
            )
        return None
