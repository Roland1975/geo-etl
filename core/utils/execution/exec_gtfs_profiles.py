# core/utils/execution/exec_gtfs_profiles.py

import csv
from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from shapely import wkt as shapely_wkt

from core.utils.config.infra_prepared_resolver import resolve_active_infra_prepared_dir

logger = logging.getLogger(__name__)

_PRUNE_POLYGON_COLS = ("prune_polygon_scope", "country_iso2", "polygon_wkt", "description", "enabled", "contract_ref", "code_entrypoint")
_GTFS_PROFILE_COLS = ("profile_id", "country_iso2", "transit_reference_date", "transit_reference_time", "prune_polygon_scope", "gtfs_min_stops_per_trip", "calendar_patch_start_date", "calendar_patch_end_date", "stop_times_window", "osm_bundle_id", "enabled", "contract_ref", "code_entrypoint")
_GTFS_PREP_ONLY_COLS = ("raw_source_key", "source_agency_id_filter", "exclude_agency_ids_pipe")
_SCOPE_RE = re.compile(r"^[A-Z0-9_]+$")
_PROFILE_ID_RE = re.compile(r"^[a-z0-9_]+$")
_COUNTRY_RE = re.compile(r"^(?:\*|[A-Z]{2})$")
_TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
_WINDOW_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$")


def load_gtfs_prune_polygons_cfg(config: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """[REG-GEN-DAT-01] [GLOBAL-ARC-25] Loads and strictly validates gtfs_prune_polygons_cfg.csv."""
    csv_path = Path(str(config["global.gtfs_prune_polygons_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Missing gtfs_prune_polygons_cfg CSV: {csv_path}")
    reader = csv.DictReader([ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    if reader.fieldnames is None or not set(_PRUNE_POLYGON_COLS).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: expected {_PRUNE_POLYGON_COLS}")
    polygons: Dict[str, Dict[str, Any]] = {}
    for row in reader:
        for col in _PRUNE_POLYGON_COLS:
            val = row[col]
            if val is None or not val.strip() or val.strip().upper() == "NULL":
                raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Empty or NULL value in column '{col}' of {csv_path}")
        scope, country, en_raw = row["prune_polygon_scope"].strip(), row["country_iso2"].strip(), row["enabled"].strip()
        if not _SCOPE_RE.fullmatch(scope) or scope in polygons:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid or duplicate prune_polygon_scope '{scope}' in {csv_path}")
        if not _COUNTRY_RE.fullmatch(country) or en_raw not in ("true", "false"):
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid country_iso2 '{country}' or enabled '{en_raw}' for scope '{scope}'")
        desc, wkt_str = row["description"].strip(), row["polygon_wkt"].strip()
        if not wkt_str.upper().startswith("POLYGON(("):
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] polygon_wkt must start with POLYGON(( for scope '{scope}'")
        try:
            geom = shapely_wkt.loads(wkt_str)
        except Exception as exc:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Invalid WKT geometry for scope '{scope}': {exc}") from exc
        if geom.geom_type != "Polygon" or not geom.is_valid or geom.is_empty:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid or non-Polygon geometry for scope '{scope}'")
        polygons[scope] = {
            "prune_polygon_scope": scope, "country_iso2": country, "polygon_wkt": wkt_str,
            "polygon_wkt_sha256": hashlib.sha256(wkt_str.encode("utf-8")).hexdigest(),
            "description": desc, "enabled": en_raw == "true",
            "contract_ref": row["contract_ref"].strip(), "code_entrypoint": row["code_entrypoint"].strip(),
        }
    if not polygons:
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Empty gtfs_prune_polygons_cfg CSV: {csv_path}")
    return polygons


def load_gtfs_profiles_cfg(config: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """[REG-GEN-DAT-01] [GLOBAL-ARC-25] Loads and strictly validates gtfs_profiles_cfg.csv with polygon FK resolution."""
    polygons = load_gtfs_prune_polygons_cfg(config)
    csv_path = Path(str(config["global.gtfs_profiles_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Missing gtfs_profiles_cfg CSV: {csv_path}")
    reader = csv.DictReader([ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    if reader.fieldnames is None or not set(_GTFS_PROFILE_COLS).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: expected {_GTFS_PROFILE_COLS}")
    profiles: Dict[str, Dict[str, Any]] = {}
    for row in reader:
        for col in _GTFS_PROFILE_COLS:
            val = row[col]
            if val is None or not val.strip() or val.strip().upper() == "NULL":
                raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Empty or NULL value in column '{col}' of {csv_path}")
        pid, country, en_raw = row["profile_id"].strip(), row["country_iso2"].strip(), row["enabled"].strip()
        if not _PROFILE_ID_RE.fullmatch(pid) or pid in profiles:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid or duplicate profile_id '{pid}' in {csv_path}")
        if not _COUNTRY_RE.fullmatch(country) or en_raw not in ("true", "false"):
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid country_iso2 '{country}' or enabled '{en_raw}' for profile '{pid}'")
        ref_date, ref_time = row["transit_reference_date"].strip(), row["transit_reference_time"].strip()
        try:
            datetime.strptime(ref_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid transit_reference_date '{ref_date}' for profile '{pid}'") from exc
        if not _TIME_RE.fullmatch(ref_time):
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid transit_reference_time '{ref_time}' for profile '{pid}'")
        scope = row["prune_polygon_scope"].strip()
        if scope not in polygons:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Unknown FK prune_polygon_scope '{scope}' for profile '{pid}'")
        try:
            min_stops = int(row["gtfs_min_stops_per_trip"].strip())
        except ValueError as exc:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid integer gtfs_min_stops_per_trip for profile '{pid}'") from exc
        if min_stops < 2:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] gtfs_min_stops_per_trip must be >= 2 for profile '{pid}', got {min_stops}")
        cal_start, cal_end = row["calendar_patch_start_date"].strip(), row["calendar_patch_end_date"].strip()
        try:
            start_dt, end_dt = datetime.strptime(cal_start, "%Y%m%d"), datetime.strptime(cal_end, "%Y%m%d")
        except ValueError as exc:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid calendar_patch dates '{cal_start}'..'{cal_end}' for profile '{pid}'") from exc
        if start_dt > end_dt:
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Inverted calendar_patch window '{cal_start}' > '{cal_end}' for profile '{pid}'")
        win = row["stop_times_window"].strip()
        if win != "ALL_DAY":
            m_win = _WINDOW_RE.fullmatch(win)
            if not m_win or (int(m_win.group(1)) * 60 + int(m_win.group(2))) >= (int(m_win.group(3)) * 60 + int(m_win.group(4))):
                raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid stop_times_window '{win}' for profile '{pid}'")
        bundle_id = row["osm_bundle_id"].strip()
        if not _PROFILE_ID_RE.fullmatch(bundle_id):
            raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Invalid osm_bundle_id '{bundle_id}' for profile '{pid}'")
        profiles[pid] = {
            "profile_id": pid, "country_iso2": country, "transit_reference_date": ref_date,
            "transit_reference_time": ref_time, "prune_polygon_scope": scope, "gtfs_min_stops_per_trip": min_stops,
            "calendar_patch_start_date": cal_start, "calendar_patch_end_date": cal_end, "stop_times_window": win,
            "osm_bundle_id": bundle_id, "enabled": en_raw == "true", "polygon_wkt": polygons[scope]["polygon_wkt"],
            "polygon_wkt_sha256": polygons[scope]["polygon_wkt_sha256"],
            "contract_ref": row["contract_ref"].strip(), "code_entrypoint": row["code_entrypoint"].strip(),
        }
    if not profiles:
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Empty gtfs_profiles_cfg CSV: {csv_path}")
    return profiles


def resolve_active_gtfs_profile(config: Mapping[str, Any], profile_id_override: Optional[str] = None) -> Dict[str, Any]:
    """[REG-GEN-DAT-01] [GLOBAL-ARC-25] Resolves active GTFS profile from CSV SSOT with country scope enforcement."""
    polygons, profiles = load_gtfs_prune_polygons_cfg(config), load_gtfs_profiles_cfg(config)
    pid = (profile_id_override if profile_id_override is not None else str(config["global.active_gtfs_profile"])).strip().strip('"').strip("'")
    if pid not in profiles:
        raise KeyError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Unknown GTFS profile_id '{pid}' (available: {sorted(profiles)})")
    prof, poly = profiles[pid], polygons[profiles[pid]["prune_polygon_scope"]]
    if not prof["enabled"] or not poly["enabled"]:
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] GTFS profile '{pid}' or polygon '{prof['prune_polygon_scope']}' is disabled")
    active_countries = {str(c).strip() for c in config["global.active_countries"]}
    concrete_active = {c for c in active_countries if c != "*"}
    if prof["country_iso2"] not in active_countries or poly["country_iso2"] not in active_countries:
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] GTFS profile '{pid}' country scope out of active_countries {sorted(active_countries)}")
    if (prof["country_iso2"] != "*" and bool(concrete_active - {prof["country_iso2"]})) or (poly["country_iso2"] != "*" and bool(concrete_active - {poly["country_iso2"]})):
        raise ValueError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-14] GTFS profile '{pid}' (country={prof['country_iso2']}, poly={poly['country_iso2']}) does not cover active_countries {sorted(concrete_active)}")
    resolved = dict(prof)
    resolved["transit_reference_datetime"] = f"{prof['transit_reference_date']}T{prof['transit_reference_time']}"
    return resolved


def compute_gtfs_bundle_fingerprint(
    config: Mapping[str, Any],
    operators_resolved: Optional[Sequence[Mapping[str, Any]]] = None,
    profile_id_override: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """[REG-GEN-DAT-01] [GLOBAL-ARC-25] Computes deterministic infra_v3 GTFS bundle hash (excluding transit_reference_time)."""
    prof = resolve_active_gtfs_profile(config, profile_id_override=profile_id_override)
    hex_len = int(config["global.valhalla_cache_fingerprint_hex_len"])
    src_p = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
    rt_p = Path(str(config["global.gtfs_route_types_cfg_csv"]).strip().strip('"').strip("'"))
    src_sha = "missing"
    if src_p.is_file():
        raw_src = src_p.read_bytes()
        act_c = {str(c).strip() for c in config["global.active_countries"]}
        data_lines = [ln for ln in raw_src.decode("utf-8").splitlines(keepends=True) if ln.strip() and not ln.lstrip().startswith("#")]
        hdr_cols = next(csv.reader([data_lines[0]])) if data_lines else []
        if data_lines and "country_iso2" in hdr_cols:
            c_idx = hdr_cols.index("country_iso2")
            en_idx = hdr_cols.index("enabled") if "enabled" in hdr_cols else -1
            keep_idx = [i for i, col in enumerate(hdr_cols) if col not in _GTFS_PREP_ONLY_COLS]
            kept = [",".join(hdr_cols[i] for i in keep_idx) + "\n"] + [
                ",".join(row_c[i] for i in keep_idx if i < len(row_c)) + "\n"
                for ln in data_lines[1:]
                if len(row_c := next(csv.reader([ln]))) > c_idx
                and row_c[c_idx].strip() in act_c
                and (en_idx < 0 or (len(row_c) > en_idx and row_c[en_idx].strip().lower() == "true"))
            ]
            raw_src = "".join(kept).encode("utf-8")
        else:
            raw_src = "".join(data_lines).encode("utf-8")
        src_sha = hashlib.sha256(raw_src).hexdigest()
    rt_sha = (
        hashlib.sha256("".join(ln for ln in rt_p.read_text(encoding="utf-8").splitlines(keepends=True) if ln.strip() and not ln.lstrip().startswith("#")).encode("utf-8")).hexdigest()
        if rt_p.is_file() else "missing"
    )
    manifest: Dict[str, Any] = {
        "hash_algorithm_version": "infra_v3_gtfs_bundle", "transit_reference_date": prof["transit_reference_date"],
        "prune_polygon_scope": prof["prune_polygon_scope"], "gtfs_prune_polygon_sha256": prof["polygon_wkt_sha256"],
        "gtfs_min_stops_per_trip": prof["gtfs_min_stops_per_trip"],
        "calendar_patch_window": [prof["calendar_patch_start_date"], prof["calendar_patch_end_date"]],
        "stop_times_window": prof["stop_times_window"],
        "gtfs_sources_cfg_sha256": src_sha,
        "gtfs_route_types_cfg_sha256": rt_sha,
    }
    prep_dir = resolve_active_infra_prepared_dir(config)
    has_prepared = prep_dir is not None and (prep_dir / "gtfs_normalized").is_dir()
    has_legacy = "global.gtfs_root_dir" in config and Path(str(config["global.gtfs_root_dir"]).strip().strip('"').strip("'")).is_dir()
    if operators_resolved is None and (has_prepared or has_legacy):
        try:
            from tools.build_transit_baseline import TransitBaselineTool
            operators_resolved = TransitBaselineTool.resolve_all_operator_sources(dict(config), prof, conn=None)
        except (FileNotFoundError, RuntimeError, ValueError, KeyError) as exc:
            logger.warning(
                "[REG-GTFS-01] Operator resolution fallback to gtfs_release in bundle fingerprint: %s",
                exc,
            )
            operators_resolved = None
    if operators_resolved is not None:
        fp_keys = ("operator_name", "resolved_release_tag", "feed_sha256", "prune_polygon_scope", "used_fallback")
        manifest["operators_resolved"] = sorted(
            (
                {k: (bool(op[k]) if k == "used_fallback" else op[k]) for k in fp_keys}
                if all(k in op for k in fp_keys)
                else dict(op)
                for op in operators_resolved
            ),
            key=lambda item: str(item["operator_name"]),
        )
    elif "global.gtfs_release" in config:
        manifest["gtfs_release"] = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:hex_len], manifest
