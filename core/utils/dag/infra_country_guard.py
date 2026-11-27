# core/utils/dag/infra_country_guard.py

import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set
from shapely import wkt as shapely_wkt
from shapely.geometry import Point, box as shapely_box

from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.execution.exec_gtfs_profiles import load_gtfs_profiles_cfg, load_gtfs_prune_polygons_cfg
from core.utils.geometry.halo_envelope import compute_halo_bbox

logger = logging.getLogger(__name__)


def resolve_expected_gtfs_operators(config: Mapping[str, Any]) -> Set[str]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Resolves all enabled=true GTFS operator_name values from gtfs_sources_cfg.csv (country-agnostic)."""
    gtfs_csv = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
    if not gtfs_csv.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing gtfs_sources_cfg_csv: {gtfs_csv.as_posix()}")
    gtfs_lines = [ln for ln in gtfs_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return {
        r["operator_name"].strip()
        for r in csv.DictReader(gtfs_lines)
        if r["enabled"].strip().lower() == "true" and r["operator_name"].strip()
    }


def resolve_compiled_artifact_operators(
    config: Mapping[str, Any],
    manifest: Optional[Mapping[str, Any]],
    cache_info: Optional[Mapping[str, Any]] = None,
) -> Optional[Set[str]]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Intersects operators_resolved across compiled GTFS/transit manifests (empty list -> set())."""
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
    compiled: Optional[Set[str]] = None
    for p in candidates:
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-14] [REG-GTFS-01] Skipping unreadable compiled manifest %s: %s", p, exc)
            continue
        if isinstance(doc, dict) and "operators_resolved" in doc and isinstance(doc["operators_resolved"], list):
            found: Set[str] = {
                str(item["operator_name"]).strip()
                for item in doc["operators_resolved"]
                if isinstance(item, Mapping) and "operator_name" in item and str(item["operator_name"]).strip()
            }
            compiled = found if compiled is None else (compiled & found)
    return compiled


def check_toi_profile_geometry_inclusion(
    config: Mapping[str, Any],
    toi_slug: Optional[str] = None,
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Verifies geometric inclusion of TOI+halo & central hub inside the GTFS profile polygon & datalake BBOX."""
    slug = (toi_slug if toi_slug is not None else str(config["global.active_toi"])).strip().strip('"').strip("'")
    pid = (profile_id if profile_id is not None else str(config["global.active_gtfs_profile"])).strip().strip('"').strip("'")
    polygons = load_gtfs_prune_polygons_cfg(config)
    profiles = load_gtfs_profiles_cfg(config)
    if pid not in profiles:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown GTFS profile_id '{pid}' (available: {sorted(profiles)})")
        raise KeyError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown GTFS profile_id '{pid}' (available: {sorted(profiles)})")
    poly_scope = str(profiles[pid]["prune_polygon_scope"])
    poly = shapely_wkt.loads(str(polygons[poly_scope]["polygon_wkt"]))
    toi_spec = resolve_toi_context(config, toi_slug=slug, require_enabled=False)
    if toi_spec is not None:
        toi_bbox = [float(x) for x in toi_spec["bbox"]]
        halo_km = float(toi_spec["halo_buffer_km"])
        hub_pt: Optional[Point] = Point(float(toi_spec["central_hub_lon"]), float(toi_spec["central_hub_lat"]))
    elif f"global.toi_{slug}" in config:
        toi_bbox = [float(x) for x in config[f"global.toi_{slug}"]]
        halo_km = float(config["global.halo_buffer_km"])
        hub_pt = None
    else:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown TOI '{slug}' for geometry inclusion check.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Unknown TOI '{slug}' for geometry inclusion check.")
    halo_bbox = compute_halo_bbox(toi_bbox, halo_km)
    hbox = shapely_box(*halo_bbox)
    pbox = shapely_box(*poly.bounds)
    in_datalake_bbox = (
        bool(shapely_box(*[float(x) for x in config["global.overture_datalake_bbox"]]).covers(hbox))
        if "global.overture_datalake_bbox" in config
        else True
    )
    in_polygon_bounds = bool(pbox.covers(hbox))
    intersects_polygon = bool(poly.intersects(hbox))
    hub_in_polygon = bool(poly.covers(hub_pt)) if hub_pt is not None else True
    failures: List[str] = []
    if not in_datalake_bbox:
        failures.append("toi_halo_exceeds_datalake_bbox")
    if not in_polygon_bounds:
        failures.append("toi_halo_exceeds_profile_polygon_bounds")
    if not intersects_polygon:
        failures.append("toi_halo_disjoint_from_profile_polygon")
    if not hub_in_polygon:
        failures.append("central_hub_outside_profile_polygon")
    return {
        "ok": not failures,
        "toi": slug,
        "profile_id": pid,
        "prune_polygon_scope": poly_scope,
        "halo_bbox": halo_bbox,
        "in_datalake_bbox": in_datalake_bbox,
        "in_polygon_bounds": in_polygon_bounds,
        "intersects_polygon": intersects_polygon,
        "hub_in_polygon": hub_in_polygon,
        "failures": failures,
    }


def verify_toi_infra_coverage(
    config: Mapping[str, Any],
    manifest: Optional[Mapping[str, Any]] = None,
    cache_info: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-GTFS-01] Enforces geometric TOI inclusion and 100% enabled GTFS operator exhaustiveness on compiled artifacts."""
    geom = check_toi_profile_geometry_inclusion(config)
    if not geom["ok"]:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{geom['toi']}' geometric coverage gap for GTFS profile '{geom['profile_id']}' (polygon={geom['prune_polygon_scope']}, failures={geom['failures']}, halo_bbox={geom['halo_bbox']}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] TOI '{geom['toi']}' geometric coverage gap for GTFS profile '{geom['profile_id']}' (polygon={geom['prune_polygon_scope']}, failures={geom['failures']}, halo_bbox={geom['halo_bbox']}).")
    expected_ops = resolve_expected_gtfs_operators(config)
    if not expected_ops:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Zero enabled GTFS operators declared in gtfs_sources_cfg.csv for profile '{geom['profile_id']}'.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Zero enabled GTFS operators declared in gtfs_sources_cfg.csv for profile '{geom['profile_id']}'.")
    compiled_ops: Optional[Set[str]] = None
    if manifest is not None or cache_info is not None:
        compiled_ops = resolve_compiled_artifact_operators(config, manifest, cache_info=cache_info)
        if compiled_ops is not None:
            missing_ops = sorted(expected_ops - compiled_ops)
            if missing_ops:
                logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Incomplete compiled GTFS bundle for TOI '{geom['toi']}' and profile '{geom['profile_id']}' (source=compiled_artifact, missing_operators={missing_ops}, expected_operators={sorted(expected_ops)}, compiled_operators={sorted(compiled_ops)}).")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Incomplete compiled GTFS bundle for TOI '{geom['toi']}' and profile '{geom['profile_id']}' (source=compiled_artifact, missing_operators={missing_ops}, expected_operators={sorted(expected_ops)}, compiled_operators={sorted(compiled_ops)}).")
    return {
        "toi": geom["toi"],
        "profile_id": geom["profile_id"],
        "prune_polygon_scope": geom["prune_polygon_scope"],
        "geometry_ok": True,
        "expected_operators": sorted(expected_ops),
        "compiled_operators": sorted(compiled_ops) if compiled_ops is not None else None,
    }
