# tools/mixins/build_transit_baseline/mixin_gtfs_catalog.py

import csv
from datetime import datetime
import hashlib
import io
import logging
from pathlib import Path
import re
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile
import duckdb

from core.utils.config.infra_prepared_resolver import resolve_infra_prepared_gtfs_source_path
from core.utils.execution.exec_gtfs_profiles import load_gtfs_prune_polygons_cfg

logger = logging.getLogger(__name__)

_REQUIRED_GTFS_FILES = ("stops.txt", "trips.txt", "stop_times.txt", "routes.txt")
_CALENDAR_GTFS_FILES = ("calendar.txt", "calendar_dates.txt")
_WINDOW_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$")
_FEED_SHA256_CACHE: Dict[Tuple[Any, ...], str] = {}


class GtfsCatalogMixin:
    """[REG-GTFS-01] & [GLOBAL-ARC-27] Multi-operator GTFS Bronze catalog, 4-check quality gate & traced fallback."""

    @staticmethod
    def compute_feed_sha256(source_path: Path) -> str:
        digest = hashlib.sha256()
        if source_path.is_file():
            st = source_path.stat()
            if st.st_size == 0:
                raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Empty GTFS archive: {source_path}")
            cache_key: Tuple[Any, ...] = (source_path.resolve().as_posix(), st.st_size, st.st_mtime_ns)
            if cache_key in _FEED_SHA256_CACHE:
                return _FEED_SHA256_CACHE[cache_key]
            with source_path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
            return _FEED_SHA256_CACHE.setdefault(cache_key, digest.hexdigest())
        if source_path.is_dir():
            txt_files = sorted((p for p in source_path.rglob("*.txt") if p.is_file()), key=lambda p: p.relative_to(source_path).as_posix())
            if not txt_files:
                raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Empty GTFS directory (no *.txt): {source_path}")
            stats_sig = tuple((tf.relative_to(source_path).as_posix(), tf.stat().st_size, tf.stat().st_mtime_ns) for tf in txt_files)
            cache_key = (source_path.resolve().as_posix(), stats_sig)
            if cache_key in _FEED_SHA256_CACHE:
                return _FEED_SHA256_CACHE[cache_key]
            for tf, (rel, sz, _) in zip(txt_files, stats_sig):
                digest.update(f"{rel}\0{sz}\0".encode("utf-8"))
                with tf.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        digest.update(chunk)
            return _FEED_SHA256_CACHE.setdefault(cache_key, digest.hexdigest())
        raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Missing GTFS feed source: {source_path}")

    @staticmethod
    def validate_gtfs_feed_quality(
        source_path: Path, valid_from: str, valid_to: str, ref_date: str,
        conn: Optional[duckdb.DuckDBPyConnection] = None, prune_wkt: Optional[str] = None,
        min_stops: int = 2, stop_times_window: str = "ALL_DAY", enforce_csv_window: bool = True, temp_dir: Optional[Path] = None,
    ) -> Tuple[bool, str, Optional[int]]:
        is_zip = source_path.is_file() and source_path.suffix.lower() == ".zip"
        if not source_path.is_dir() and not is_zip:
            return (False, f"missing_source:{source_path.as_posix()}", None)
        names: Set[str] = set()
        if is_zip:
            try:
                with zipfile.ZipFile(source_path, "r") as zf:
                    names = {Path(n).name for n in zf.namelist() if not n.endswith("/")}
            except (zipfile.BadZipFile, OSError):
                return (False, f"corrupt_zip:{source_path.name}", None)
        else:
            names = {p.name for p in source_path.rglob("*.txt") if p.is_file()}
        missing = [f for f in _REQUIRED_GTFS_FILES if f not in names]
        if missing:
            return (False, f"missing_required_files:{','.join(missing)}", None)
        if not any(cf in names for cf in _CALENDAR_GTFS_FILES):
            return (False, "missing_calendar_files", None)
        if enforce_csv_window and not (valid_from <= ref_date <= valid_to):
            return (False, f"outside_valid_window:{ref_date}_not_in_{valid_from}..{valid_to}", None)

        dt = datetime.strptime(ref_date, "%Y-%m-%d")
        gtfs_date, weekday = dt.strftime("%Y%m%d"), dt.strftime("%A").lower()
        if conn is None or prune_wkt is None:
            if not enforce_csv_window:
                active_svcs: Set[str] = set()
                removed_svcs: Set[str] = set()
                for cf in _CALENDAR_GTFS_FILES:
                    if cf not in names:
                        continue
                    if is_zip:
                        with zipfile.ZipFile(source_path, "r") as zf:
                            match = next((n for n in zf.namelist() if not n.endswith("/") and Path(n).name == cf), None)
                            raw_txt = zf.read(match).decode("utf-8", errors="replace") if match else ""
                    else:
                        match_p = next((p for p in source_path.rglob(cf) if p.is_file()), None)
                        raw_txt = match_p.read_text(encoding="utf-8", errors="replace") if match_p else ""
                    for r in csv.DictReader(io.StringIO(raw_txt)):
                        if cf == "calendar.txt" and "start_date" in r and "end_date" in r and weekday in r:
                            if str(r["start_date"]) <= gtfs_date <= str(r["end_date"]) and str(r[weekday]) == "1":
                                active_svcs.add(str(r["service_id"]))
                        elif cf == "calendar_dates.txt" and "date" in r and str(r["date"]) == gtfs_date:
                            (active_svcs if str(r["exception_type"]) == "1" else removed_svcs).add(str(r["service_id"])) if str(r["exception_type"]) in ("1", "2") else None
                if not (active_svcs - removed_svcs):
                    return (False, f"no_active_service_on_{ref_date}", 0)
            return (True, "ok", None)

        win_sql = ""
        if stop_times_window != "ALL_DAY":
            m_win = _WINDOW_RE.fullmatch(stop_times_window.strip())
            if not m_win:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid stop_times_window='{stop_times_window}'")
            s_sec = int(m_win.group(1)) * 3600 + int(m_win.group(2)) * 60
            e_sec = int(m_win.group(3)) * 3600 + int(m_win.group(4)) * 60
            if s_sec >= e_sec:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Inverted stop_times_window='{stop_times_window}'")
            t_col = "COALESCE(NULLIF(TRIM(st.departure_time), ''), NULLIF(TRIM(st.arrival_time), ''))"
            t_sec = f"(TRY_CAST(split_part({t_col}, ':', 1) AS INTEGER)*3600 + TRY_CAST(split_part({t_col}, ':', 2) AS INTEGER)*60 + COALESCE(TRY_CAST(split_part({t_col}, ':', 3) AS INTEGER), 0))"
            win_sql = f" WHERE {t_sec} BETWEEN {s_sec} AND {e_sec}"

        if temp_dir is not None:
            temp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gtfs_qcheck_", dir=temp_dir.as_posix() if temp_dir is not None else None) as tmp_s:
            probe_dir = source_path
            if is_zip:
                probe_dir = Path(tmp_s) / "unzipped"
                probe_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(source_path, "r") as zf:
                    zf.extractall(probe_dir)
            stops_f = next((p for p in probe_dir.rglob("stops.txt") if p.is_file()), None)
            if stops_f is None:
                return (False, "missing_required_files:stops.txt", 0)
            op_root = stops_f.parent
            q_parts: List[str] = []
            csv_opts = "ALL_VARCHAR=TRUE, delim=',', quote='\"', escape='\"', null_padding=true"
            if (op_root / "calendar.txt").is_file():
                q_parts.append(f"SELECT service_id FROM read_csv_auto('{(op_root / 'calendar.txt').as_posix()}', {csv_opts}) WHERE start_date <= '{gtfs_date}' AND end_date >= '{gtfs_date}' AND {weekday} = '1'")
            if (op_root / "calendar_dates.txt").is_file():
                q_parts.append(f"SELECT service_id FROM read_csv_auto('{(op_root / 'calendar_dates.txt').as_posix()}', {csv_opts}) WHERE date = '{gtfs_date}' AND exception_type = '1'")
            u_sql = " UNION ".join(q_parts)
            if (op_root / "calendar_dates.txt").is_file():
                u_sql = f"({u_sql}) EXCEPT SELECT service_id FROM read_csv_auto('{(op_root / 'calendar_dates.txt').as_posix()}', {csv_opts}) WHERE date = '{gtfs_date}' AND exception_type = '2'"
            conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_qcheck_active_svcs AS {u_sql}")
            svc_row = conn.execute("SELECT COUNT(*) FROM tmp_qcheck_active_svcs").fetchone()
            if not svc_row or int(svc_row[0]) == 0:
                return (False, f"no_active_service_on_{ref_date}", 0)
            trips_row = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT st.trip_id FROM read_csv_auto('{(op_root / 'stop_times.txt').as_posix()}', {csv_opts}) st "
                f"JOIN read_csv_auto('{(op_root / 'trips.txt').as_posix()}', {csv_opts}) t ON st.trip_id = t.trip_id "
                f"JOIN tmp_qcheck_active_svcs a ON t.service_id = a.service_id "
                f"JOIN (SELECT stop_id FROM read_csv_auto('{stops_f.as_posix()}', {csv_opts}) "
                f"WHERE ST_Within(ST_Point(TRY_CAST(stop_lon AS DOUBLE), TRY_CAST(stop_lat AS DOUBLE)), ST_GeomFromText('{prune_wkt}'))) s ON st.stop_id = s.stop_id"
                f"{win_sql} GROUP BY st.trip_id HAVING COUNT(*) >= {int(min_stops)})"
            ).fetchone()
            trips_cnt = int(trips_row[0]) if trips_row else 0
            return (True, "ok", trips_cnt) if trips_cnt > 0 else (False, "zero_valid_trips_after_pruning", 0)

    @classmethod
    def resolve_operator_gtfs_source(cls: Any, op_row: Dict[str, str], active_profile: Dict[str, Any], config: Dict[str, Any], conn: Optional[duckdb.DuckDBPyConnection] = None) -> Dict[str, Any]:
        gtfs_root: Optional[Path] = Path(str(config["global.gtfs_root_dir"]).strip().strip('"').strip("'")) if "global.gtfs_root_dir" in config else None
        op_name, folder = op_row["operator_name"], op_row["folder_name"]
        prim_tag, fb_tag, raw_scope = op_row["operator_release_tag"], op_row["fallback_release_tag"], op_row["prune_polygon_scope"]
        if raw_scope == "INHERIT":
            eff_scope, eff_wkt = str(active_profile["prune_polygon_scope"]), str(active_profile["polygon_wkt"])
        else:
            polygons = load_gtfs_prune_polygons_cfg(config)
            if raw_scope not in polygons:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Unknown prune_polygon_scope '{raw_scope}' for operator '{op_name}'")
            poly = polygons[raw_scope]
            if not poly["enabled"]:
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Disabled prune_polygon_scope '{raw_scope}' for operator '{op_name}'")
            eff_scope, eff_wkt = raw_scope, str(poly["polygon_wkt"])

        ref_date, min_stops, st_win = str(active_profile["transit_reference_date"]), int(active_profile["gtfs_min_stops_per_trip"]), str(active_profile["stop_times_window"])
        nvme_temp_dir = Path(str(config["engine.temp_dir"]).strip().strip('"').strip("'"))
        prim_path = resolve_infra_prepared_gtfs_source_path(config, gtfs_root, prim_tag, folder)
        ok, reason, trips_cnt = cls.validate_gtfs_feed_quality(
            prim_path, op_row["valid_from"], op_row["valid_to"], ref_date, conn=conn, prune_wkt=eff_wkt, min_stops=min_stops, stop_times_window=st_win, enforce_csv_window=True, temp_dir=nvme_temp_dir)
        base_meta: Dict[str, Any] = {
            "operator_name": op_name, "country_iso2": op_row["country_iso2"], "folder_name": folder,
            "id_prefix": op_row["id_prefix"], "default_stop_label": op_row["default_stop_label"],
            "default_route_label": op_row["default_route_label"], "rail_fallback_mode": op_row["rail_fallback_mode"],
            "rail_fallback_exclude_subclasses_pipe": op_row["rail_fallback_exclude_subclasses_pipe"],
            "primary_release_tag": prim_tag, "fallback_release_tag": fb_tag,
            "prune_polygon_scope": eff_scope, "prune_wkt": eff_wkt,
        }
        if ok:
            return dict(base_meta, resolved_release_tag=prim_tag, used_fallback=False, fallback_reason="NONE", source_path=prim_path.as_posix(), feed_sha256=cls.compute_feed_sha256(prim_path), valid_trips_probe=trips_cnt)
        if fb_tag == "NONE":
            logger.error(f"[REG-GTFS-01] [GLOBAL-ARC-27] Operator '{op_name}' primary release '{prim_tag}' failed ({reason}) and fallback_release_tag is NONE.")
            raise RuntimeError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Operator '{op_name}' primary release '{prim_tag}' failed ({reason}) and fallback_release_tag is NONE.")
        logger.warning(f"[REG-GTFS-01] Operator '{op_name}' primary release '{prim_tag}' failed ({reason}); attempting explicit fallback '{fb_tag}'")
        fb_path = resolve_infra_prepared_gtfs_source_path(config, gtfs_root, fb_tag, folder)
        fb_ok, fb_reason, fb_trips = cls.validate_gtfs_feed_quality(
            fb_path, op_row["valid_from"], op_row["valid_to"], ref_date, conn=conn, prune_wkt=eff_wkt, min_stops=min_stops, stop_times_window=st_win, enforce_csv_window=False, temp_dir=nvme_temp_dir)
        if not fb_ok:
            logger.error(f"[REG-GTFS-01] [GLOBAL-ARC-27] Operator '{op_name}' primary '{prim_tag}' ({reason}) and fallback '{fb_tag}' ({fb_reason}) both failed.")
            raise RuntimeError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Operator '{op_name}' primary '{prim_tag}' ({reason}) and fallback '{fb_tag}' ({fb_reason}) both failed.")
        return dict(base_meta, resolved_release_tag=fb_tag, used_fallback=True, fallback_reason=reason, source_path=fb_path.as_posix(), feed_sha256=cls.compute_feed_sha256(fb_path), valid_trips_probe=fb_trips)

    @classmethod
    def resolve_all_operator_sources(cls: Any, config: Dict[str, Any], active_profile: Dict[str, Any], conn: Optional[duckdb.DuckDBPyConnection] = None) -> List[Dict[str, Any]]:
        sources = sorted((r for r in cls.load_gtfs_sources_cfg(config) if r["enabled"] == "true"), key=lambda item: item["operator_name"])
        if not sources:
            raise ValueError("[REG-GTFS-01] [GLOBAL-ARC-25] No enabled GTFS operators found in gtfs_sources_cfg.csv.")
        return [cls.resolve_operator_gtfs_source(row, active_profile, config, conn=conn) for row in sources]
