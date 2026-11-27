# tools/mixins/build_transit_baseline/mixin_gtfs_queries.py

import csv
from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set
import duckdb

_VALID_GTFS_MODES = {"tram", "metro", "rail", "bus"}
_VALID_GTFS_CATEGORIES = {"heavy_surface", "heavy_grade_separated", "heavy_national_rail", "surface_bus"}
_VALID_FALLBACK_MODES = {"NONE", "OVERTURE_STANDARD_GAUGE"}
_RELEASE_TAG_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PRUNE_SCOPE_RE = re.compile(r"^[A-Z0-9_]+$")
_RAW_SRC_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SOURCES_COLS = (
    "operator_name", "country_iso2", "folder_name", "id_prefix", "enabled", "default_stop_label",
    "default_route_label", "rail_fallback_mode", "rail_fallback_exclude_subclasses_pipe",
    "operator_release_tag", "fallback_release_tag", "valid_from", "valid_to", "prune_polygon_scope",
    "raw_source_key", "source_agency_id_filter", "exclude_agency_ids_pipe",
    "contract_ref", "code_entrypoint",
)
_ROUTE_TYPES_COLS = (
    "gtfs_route_type_code", "mode", "category", "stop_label",
    "route_label", "enabled", "contract_ref", "code_entrypoint",
)


class GtfsQueriesMixin:
    """[REG-GTFS-01] & [GLOBAL-ARC-31] Strict GTFS CSV loaders and operator-prefixed DuckDB SQL projections."""

    @staticmethod
    def load_gtfs_sources_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        csv_path = Path(str(config["global.gtfs_sources_cfg_csv"]))
        if not csv_path.is_file():
            raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Missing GTFS sources CSV: {csv_path}")
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        reader = csv.DictReader(lines)
        if not reader.fieldnames or any(c not in reader.fieldnames for c in _SOURCES_COLS):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: {reader.fieldnames}")
        active_countries = {str(c).strip() for c in config["global.active_countries"] if str(c).strip()}
        seen_ops: Set[str] = set()
        rows: List[Dict[str, str]] = []
        for idx, raw_row in enumerate(reader, start=1):
            clean_row: Dict[str, str] = {}
            for col in _SOURCES_COLS:
                val = raw_row[col]
                if val is None or not val.strip() or val.strip().upper() == "NULL":
                    raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty/NULL '{col}' at row {idx} of {csv_path}")
                clean_row[col] = val.strip()
            if clean_row["operator_name"] in seen_ops:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Duplicate operator_name='{clean_row['operator_name']}' at row {idx}")
            seen_ops.add(clean_row["operator_name"])
            if not re.fullmatch(r"\*|[A-Z]{2}", clean_row["country_iso2"]):
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid country_iso2='{clean_row['country_iso2']}' at row {idx}")
            if clean_row["enabled"] not in ("true", "false"):
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid enabled='{clean_row['enabled']}' at row {idx}")
            if clean_row["rail_fallback_mode"] not in _VALID_FALLBACK_MODES:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid rail_fallback_mode='{clean_row['rail_fallback_mode']}' at row {idx}")
            if not _RELEASE_TAG_RE.fullmatch(clean_row["operator_release_tag"]) or clean_row["operator_release_tag"] == "NONE":
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid operator_release_tag='{clean_row['operator_release_tag']}' at row {idx}")
            if clean_row["fallback_release_tag"] != "NONE" and not _RELEASE_TAG_RE.fullmatch(clean_row["fallback_release_tag"]):
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid fallback_release_tag='{clean_row['fallback_release_tag']}' at row {idx}")
            try:
                v_from = datetime.strptime(clean_row["valid_from"], "%Y-%m-%d")
                v_to = datetime.strptime(clean_row["valid_to"], "%Y-%m-%d")
            except ValueError as exc:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid valid_from/valid_to dates at row {idx}") from exc
            if v_from > v_to:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Inverted validity window '{clean_row['valid_from']}' > '{clean_row['valid_to']}' at row {idx}")
            if clean_row["prune_polygon_scope"] != "INHERIT" and not _PRUNE_SCOPE_RE.fullmatch(clean_row["prune_polygon_scope"]):
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid prune_polygon_scope='{clean_row['prune_polygon_scope']}' at row {idx}")
            if not _RAW_SRC_KEY_RE.fullmatch(clean_row["raw_source_key"]) or not clean_row["source_agency_id_filter"] or not clean_row["exclude_agency_ids_pipe"]:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid raw_source_key/agency filter at row {idx}")
            if clean_row["country_iso2"] in active_countries:
                rows.append(clean_row)
        if not rows:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty GTFS sources CSV for active_countries={sorted(active_countries)}: {csv_path}")
        return rows

    @staticmethod
    def load_gtfs_route_types_cfg(config: Dict[str, Any]) -> List[Dict[str, str]]:
        csv_path = Path(str(config["global.gtfs_route_types_cfg_csv"]))
        if not csv_path.is_file():
            raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Missing GTFS route types CSV: {csv_path}")
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        reader = csv.DictReader(lines)
        if not reader.fieldnames or any(c not in reader.fieldnames for c in _ROUTE_TYPES_COLS):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: {reader.fieldnames}")
        rows: List[Dict[str, str]] = []
        for idx, raw_row in enumerate(reader, start=1):
            clean_row: Dict[str, str] = {}
            for col in _ROUTE_TYPES_COLS:
                val = raw_row[col]
                if val is None or not val.strip() or val.strip().upper() == "NULL":
                    raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty/NULL '{col}' at row {idx} of {csv_path}")
                clean_row[col] = val.strip()
            if clean_row["enabled"] not in ("true", "false"):
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid enabled='{clean_row['enabled']}' at row {idx}")
            if clean_row["mode"] not in _VALID_GTFS_MODES:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid mode='{clean_row['mode']}' at row {idx}")
            if clean_row["category"] not in _VALID_GTFS_CATEGORIES:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid category='{clean_row['category']}' at row {idx}")
            try:
                int(clean_row["gtfs_route_type_code"])
            except ValueError as exc:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Non-integer gtfs_route_type_code at row {idx}") from exc
            rows.append(clean_row)
        if not rows:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty GTFS route types CSV: {csv_path}")
        return rows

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
        csv_opts = "header=true, ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"'"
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
        csv_opts = "header=true, ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"'"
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
