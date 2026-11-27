# core/utils/dag/infra_country_guard.py

import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set

from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.execution.exec_gtfs_profiles import load_gtfs_profiles_cfg, load_gtfs_prune_polygons_cfg

logger = logging.getLogger(__name__)


def resolve_profile_covered_countries(config: Mapping[str, Any], profile_id: Optional[str] = None) -> Set[str]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Resolves the set of concrete ISO2 countries declaratively covered by a GTFS profile."""
    polygons = load_gtfs_prune_polygons_cfg(config)
    profiles = load_gtfs_profiles_cfg(config)
    pid = (profile_id if profile_id is not None else str(config["global.active_gtfs_profile"])).strip().strip('"').strip("'")
    if pid not in profiles:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown GTFS profile_id '{pid}' (available: {sorted(profiles)})")
        raise KeyError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown GTFS profile_id '{pid}' (available: {sorted(profiles)})")
    prof = profiles[pid]
    poly = polygons[prof["prune_polygon_scope"]]
    gtfs_csv = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
    if not gtfs_csv.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
    gtfs_lines = [ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    gtfs_rows = list(csv.DictReader(gtfs_lines))
    covered: Set[str] = {
        r["country_iso2"].strip()
        for r in gtfs_rows
        if r["enabled"].strip().lower() == "true" and r["country_iso2"].strip() and r["country_iso2"].strip() != "*"
    }
    if prof["country_iso2"] != "*":
        covered &= {str(prof["country_iso2"])}
    if poly["country_iso2"] != "*":
        covered &= {str(poly["country_iso2"])}
    if "global.osm_sources_cfg_csv" in config:
        osm_csv = Path(str(config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'"))
        if osm_csv.is_file():
            osm_lines = [ln for ln in osm_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            osm_rows = [r for r in csv.DictReader(osm_lines) if r["osm_bundle_id"].strip() == prof["osm_bundle_id"]]
            enabled_osm = [r for r in osm_rows if r["enabled"].strip().lower() == "true"]
            chosen_osm = enabled_osm if enabled_osm else osm_rows
            osm_countries = {r["country_iso2"].strip() for r in chosen_osm if r["country_iso2"].strip()}
            if osm_countries and "*" not in osm_countries:
                covered &= osm_countries
    return covered


def resolve_compiled_artifact_countries(
    config: Mapping[str, Any],
    manifest: Optional[Mapping[str, Any]],
    cache_info: Optional[Mapping[str, Any]] = None,
) -> Optional[Set[str]]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Projects compiled GTFS/transit manifests' operators_resolved into concrete ISO2 countries."""
    raw_candidates: List[Path] = []
    if manifest is not None and "active_artifacts" in manifest and isinstance(manifest["active_artifacts"], Mapping):
        arts = manifest["active_artifacts"]
        if "transit_baseline" in arts:
            raw_candidates.append(Path(str(arts["transit_baseline"])) / "transit_baseline_manifest.json")
        if "gtfs_patched" in arts:
            raw_candidates.append(Path(str(arts["gtfs_patched"])) / "gtfs_patched_manifest.json")
    b_hash = ""
    if cache_info is not None and "gtfs_bundle_hash" in cache_info and str(cache_info["gtfs_bundle_hash"]).strip():
        b_hash = str(cache_info["gtfs_bundle_hash"]).strip()
    elif manifest is not None and "gtfs_bundle_hash" in manifest and str(manifest["gtfs_bundle_hash"]).strip():
        b_hash = str(manifest["gtfs_bundle_hash"]).strip()
    if b_hash and b_hash != "UNAVAILABLE":
        if "global.transit_baseline_dir" in config:
            raw_candidates.append(Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / b_hash / "transit_baseline_manifest.json")
        if "global.gtfs_patched_base_dir" in config:
            raw_candidates.append(Path(str(config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'")) / b_hash / "gtfs_patched_manifest.json")
    candidates: List[Path] = []
    seen_paths: Set[str] = set()
    for p in raw_candidates:
        key = p.as_posix()
        if key not in seen_paths:
            seen_paths.add(key)
            candidates.append(p)
    gtfs_csv = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
    if not gtfs_csv.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
    gtfs_lines = [ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    op_to_country: Dict[str, str] = {r["operator_name"].strip(): r["country_iso2"].strip() for r in csv.DictReader(gtfs_lines)}
    compiled: Optional[Set[str]] = None
    for p in candidates:
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-14] [REG-GTFS-01] Skipping unreadable compiled manifest %s: %s", p, exc)
            continue
        if isinstance(doc, dict) and "operators_resolved" in doc and isinstance(doc["operators_resolved"], list) and doc["operators_resolved"]:
            found: Set[str] = set()
            for item in doc["operators_resolved"]:
                if isinstance(item, Mapping) and "operator_name" in item:
                    op_name = str(item["operator_name"]).strip()
                    if op_name in op_to_country and op_to_country[op_name] and op_to_country[op_name] != "*":
                        found.add(op_to_country[op_name])
            compiled = found if compiled is None else (compiled & found)
    return compiled


def verify_toi_profile_country_coverage(
    config: Mapping[str, Any],
    manifest: Optional[Mapping[str, Any]] = None,
    cache_info: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Enforces required_countries <= profile_covered_countries (declarative SSOT & compiled artifacts)."""
    toi_slug = str(config["global.active_toi"]).strip().strip('"').strip("'")
    profile_id = str(config["global.active_gtfs_profile"]).strip().strip('"').strip("'")
    required: Set[str] = {str(c).strip() for c in config["global.active_countries"] if str(c).strip() and str(c).strip() != "*"}
    toi_spec = resolve_toi_context(config, toi_slug=toi_slug, require_enabled=False)
    if toi_spec is not None:
        required |= {str(c).strip() for c in toi_spec["active_countries"] if str(c).strip() and str(c).strip() != "*"}
    decl = resolve_profile_covered_countries(config, profile_id=profile_id)
    miss_decl = sorted(required - decl)
    if miss_decl:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{toi_slug}' country coverage gap for GTFS profile '{profile_id}' (source=declarative_ssot, missing_countries={miss_decl}, required_countries={sorted(required)}, covered_countries={sorted(decl)}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{toi_slug}' country coverage gap for GTFS profile '{profile_id}' (source=declarative_ssot, missing_countries={miss_decl}, required_countries={sorted(required)}, covered_countries={sorted(decl)}).")
    comp: Optional[Set[str]] = None
    if manifest is not None or cache_info is not None:
        comp = resolve_compiled_artifact_countries(config, manifest, cache_info=cache_info)
        if comp is not None:
            miss_comp = sorted(required - comp)
            if miss_comp:
                logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{toi_slug}' country coverage gap for GTFS profile '{profile_id}' (source=compiled_artifact, missing_countries={miss_comp}, required_countries={sorted(required)}, covered_countries={sorted(comp)}).")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{toi_slug}' country coverage gap for GTFS profile '{profile_id}' (source=compiled_artifact, missing_countries={miss_comp}, required_countries={sorted(required)}, covered_countries={sorted(comp)}).")
    return {
        "toi": toi_slug, "profile_id": profile_id, "required_countries": sorted(required),
        "declarative_covered": sorted(decl), "compiled_covered": sorted(comp) if comp is not None else None,
    }
