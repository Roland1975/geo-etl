# core/mixins/infra_audit_drop/mixin_infra_audit_drop_checks.py

import hashlib
from pathlib import Path
import struct
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import zipfile
import zlib

from core.utils.execution.exec_gtfs_profiles import load_gtfs_profiles_cfg, resolve_active_gtfs_profile
from tools.mixins.prepare_infra_sources.mixin_infra_sources_gtfs import InfraSourcesGtfsMixin
from tools.mixins.prepare_infra_sources.mixin_infra_sources_osm import InfraSourcesOsmMixin

_FIVE_COUNTRIES: Tuple[str, ...] = ("BE", "LU", "FR", "NL", "DE")
_REQUIRED_GTFS_FILES: Tuple[str, ...] = ("stops.txt", "trips.txt", "stop_times.txt", "routes.txt")


class InfraAuditDropChecksMixin:
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-ARC-31] Read-only OSM/GTFS drop validation & profile resolution mixin."""

    def audit_drop_osm_pbfs(
        self: Any,
        osm_files: Sequence[Tuple[str, Path]],
        target_bbox: Sequence[float],
        osm_cfg_rows: Sequence[Mapping[str, str]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, str], Set[str]]:
        rows: List[Dict[str, Any]] = []
        pbf_sha: Dict[str, str] = {}
        osm_countries: Set[str] = set()
        for src_key, pbf_path in osm_files:
            size_bytes = int(pbf_path.stat().st_size)
            prefix = src_key.split("_", 1)[0].upper()
            country = prefix if prefix in _FIVE_COUNTRIES else "*"
            if size_bytes <= 0:
                rows.append({
                    "check_scope": "osm", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL", "action_plan": "FIX_RAW_DROP",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": 0, "details": f"empty_pbf file={pbf_path.name}",
                })
                continue
            try:
                pbf_bbox = InfraSourcesOsmMixin.read_osm_pbf_bbox(pbf_path)
            except (OSError, zlib.error, struct.error, ValueError) as exc:
                rows.append({
                    "check_scope": "osm", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL", "action_plan": "FIX_RAW_DROP",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": size_bytes, "details": f"corrupt_pbf error={type(exc).__name__} file={pbf_path.name}",
                })
                continue
            overlap = InfraSourcesOsmMixin.compute_bbox_overlap_ratio(pbf_bbox, target_bbox)
            if overlap <= 0.0:
                rows.append({
                    "check_scope": "osm", "item_key": src_key, "country_iso2": country,
                    "status": "WARN", "action_plan": "EXCLUDED_OUT_OF_BBOX",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": size_bytes, "details": f"overlap=0.0 file={pbf_path.name}",
                })
                continue
            h_obj = hashlib.sha256()
            with pbf_path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    h_obj.update(chunk)
            pbf_sha[src_key] = h_obj.hexdigest()
            if country in _FIVE_COUNTRIES:
                osm_countries.add(country)
            rows.append({
                "check_scope": "osm", "item_key": src_key, "country_iso2": country,
                "status": "OK", "action_plan": "INCLUDE_OSM",
                "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                "size_bytes": size_bytes, "details": f"overlap={overlap:.4f} file={pbf_path.name}",
            })
        enabled_osm = [r for r in osm_cfg_rows if r["enabled"].strip().lower() == "true"]
        rows.append({
            "check_scope": "osm_cfg_enabled", "item_key": "osm_sources_cfg", "country_iso2": "*",
            "status": "OK" if enabled_osm else "FAIL",
            "action_plan": "OSM_CFG_READY" if enabled_osm else "ENABLE_OSM_SOURCE",
            "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
            "size_bytes": len(enabled_osm), "details": f"enabled_sources={len(enabled_osm)}",
        })
        return rows, pbf_sha, osm_countries

    def audit_drop_gtfs_zips(
        self: Any,
        gtfs_files: Sequence[Tuple[str, Path]],
        drop_id: str,
        gtfs_cfg_rows: Sequence[Mapping[str, str]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, str], Set[str]]:
        enabled_keys: Dict[str, str] = {
            r["raw_source_key"].strip(): r["country_iso2"].strip()
            for r in gtfs_cfg_rows
            if r["enabled"].strip().lower() == "true"
        }
        key_country: Dict[str, str] = {
            r["raw_source_key"].strip(): r["country_iso2"].strip()
            for r in gtfs_cfg_rows
        }
        rows: List[Dict[str, Any]] = []
        gtfs_sha: Dict[str, str] = {}
        gtfs_countries: Set[str] = set()
        for src_key, zpath in gtfs_files:
            size_bytes = int(zpath.stat().st_size)
            parent_iso = zpath.parent.name.upper()
            country = key_country[src_key] if src_key in key_country else (parent_iso if len(parent_iso) == 2 and parent_iso.isalpha() else "*")
            if size_bytes <= 0:
                rows.append({
                    "check_scope": "gtfs", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL", "action_plan": "FIX_RAW_DROP",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": 0, "details": f"empty_zip file={zpath.name}",
                })
                continue
            try:
                with zipfile.ZipFile(zpath, "r") as zf:
                    info_by_name = {Path(info.filename).name: info.file_size for info in zf.infolist() if not info.is_dir()}
                missing_req = [req for req in _REQUIRED_GTFS_FILES if req not in info_by_name or info_by_name[req] <= 0]
                has_cal = ("calendar.txt" in info_by_name and info_by_name["calendar.txt"] > 0) or (
                    "calendar_dates.txt" in info_by_name and info_by_name["calendar_dates.txt"] > 0
                )
                min_d, max_d = InfraSourcesGtfsMixin.inspect_gtfs_zip_dates(zpath)
            except (zipfile.BadZipFile, OSError, KeyError, ValueError, RuntimeError) as exc:
                rows.append({
                    "check_scope": "gtfs", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL", "action_plan": "FIX_RAW_DROP",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": size_bytes, "details": f"corrupt_zip error={type(exc).__name__} file={zpath.name}",
                })
                continue
            if missing_req or not has_cal:
                miss_str = ",".join(missing_req + ([] if has_cal else ["calendar*.txt"]))
                rows.append({
                    "check_scope": "gtfs", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL", "action_plan": "FIX_RAW_DROP",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": size_bytes, "details": f"missing_gtfs_files={miss_str} file={zpath.name}",
                })
                continue
            if max_d is not None and max_d < drop_id:
                is_active = src_key in enabled_keys
                rows.append({
                    "check_scope": "gtfs", "item_key": src_key, "country_iso2": country,
                    "status": "FAIL" if is_active else "WARN",
                    "action_plan": "REPLACE_EXPIRED_GTFS" if is_active else "EXCLUDED_EXPIRED",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": size_bytes, "details": f"valid_to={max_d} drop={drop_id} file={zpath.name}",
                })
                continue
            h_obj = hashlib.sha256()
            with zpath.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    h_obj.update(chunk)
            gtfs_sha[src_key] = h_obj.hexdigest()
            if country in _FIVE_COUNTRIES:
                gtfs_countries.add(country)
            rows.append({
                "check_scope": "gtfs", "item_key": src_key, "country_iso2": country,
                "status": "OK", "action_plan": "INCLUDE_GTFS",
                "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                "size_bytes": size_bytes, "details": f"window={min_d}..{max_d} file={zpath.name}",
            })
        for req_key in sorted(enabled_keys):
            if req_key not in gtfs_sha:
                rows.append({
                    "check_scope": "gtfs_cfg_required", "item_key": req_key, "country_iso2": enabled_keys[req_key],
                    "status": "FAIL", "action_plan": "ADD_MISSING_GTFS",
                    "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                    "size_bytes": 0, "details": f"missing_active_gtfs_key={req_key}",
                })
        return rows, gtfs_sha, gtfs_countries

    def audit_five_country_coverage(
        self: Any,
        osm_countries: Set[str],
        gtfs_countries: Set[str],
    ) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for country in _FIVE_COUNTRIES:
            has_osm = country in osm_countries
            has_gtfs = country in gtfs_countries
            covered = has_osm and has_gtfs
            rows.append({
                "check_scope": "country_coverage", "item_key": f"country_{country}", "country_iso2": country,
                "status": "OK" if covered else "FAIL",
                "action_plan": "COVERED" if covered else "ADD_MISSING_COUNTRY_ARCHIVE",
                "target_gtfs_bundle_hash": "", "target_tiles_hash": "",
                "size_bytes": 0, "details": f"osm={has_osm} gtfs={has_gtfs}",
            })
        return rows

    def resolve_target_audit_profiles(
        self: Any,
        config: Mapping[str, Any],
        profile_override: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        eff = (
            profile_override.strip()
            if (profile_override is not None and profile_override.strip())
            else str(config["infra_audit_drop.audit_profile_override"]).strip().strip('"').strip("'")
        )
        if eff:
            return [resolve_active_gtfs_profile(config, profile_id_override=eff)]
        profiles = load_gtfs_profiles_cfg(config)
        enabled_pids = sorted(pid for pid, spec in profiles.items() if spec["enabled"])
        if not enabled_pids:
            raise ValueError("[GLOBAL-ARC-52] [GLOBAL-ARC-25] No enabled GTFS profiles found in gtfs_profiles_cfg.csv.")
        return [resolve_active_gtfs_profile(config, profile_id_override=pid) for pid in enabled_pids]
