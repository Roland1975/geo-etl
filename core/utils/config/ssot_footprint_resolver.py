# core/utils/config/ssot_footprint_resolver.py

import csv
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple

from core.utils.config.infra_prepared_resolver import resolve_infra_prepared_osm_pbf

ALLOWED_METRIC_CRS: FrozenSet[str] = frozenset({"EPSG:3035"})
_OSM_SOURCES_COLS = ("osm_source_id", "osm_bundle_id", "country_iso2", "pbf_filename", "geofabrik_region", "merge_order", "enabled")


def resolve_active_csv_footprint(
    csv_rows: Mapping[str, Sequence[Mapping[str, str]]],
    toi_slug: Optional[str] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Single SSOT resolver computing active CSV footprint & validating invariants I1..I9."""
    issues: List[str] = []
    active_perimeters: Set[str] = set()
    active_countries: Set[str] = set()
    active_bundles: Set[str] = set()
    active_gtfs_profiles: Set[str] = set()
    active_operators: Set[str] = set()
    active_transit_tuples: Set[str] = set()
    has_perims, has_gtfs = "perimeters_toi_cfg.csv" in csv_rows, "gtfs_sources_cfg.csv" in csv_rows
    scoped_toi = toi_slug.strip() if (toi_slug is not None and toi_slug.strip()) else None
    if scoped_toi is not None:
        from core.utils.config.toi_ring_resolver import parse_toi_ring_slug
        ring_p = parse_toi_ring_slug(scoped_toi)
        scoped_toi = ring_p[0] if ring_p is not None else scoped_toi
    selected_perims: List[Mapping[str, str]] = []

    if has_perims:
        for row in csv_rows["perimeters_toi_cfg.csv"]:
            slug = row["toi_slug"].strip() if "toi_slug" in row else ""
            is_en = ("enabled" not in row) or (row["enabled"].strip().lower() == "true")
            if scoped_toi is not None:
                if slug == scoped_toi:
                    issues.append(f"[GLOBAL-ARC-30] I1: Scoped perimeter '{scoped_toi}' is disabled (enabled=false).") if not is_en else selected_perims.append(row)
            elif is_en:
                selected_perims.append(row)
        if scoped_toi is not None and not selected_perims and not issues:
            issues.append(f"[GLOBAL-ARC-30] I1: Scoped perimeter '{scoped_toi}' not found in perimeters_toi_cfg.csv.")
        for row in selected_perims:
            if "toi_slug" in row and row["toi_slug"].strip(): active_perimeters.add(row["toi_slug"].strip())
            if "osm_bundle_id" in row and row["osm_bundle_id"].strip(): active_bundles.add(row["osm_bundle_id"].strip())
            if "default_gtfs_profile" in row and row["default_gtfs_profile"].strip(): active_gtfs_profiles.add(row["default_gtfs_profile"].strip())
            if "active_countries_pipe" in row:
                active_countries.update(c.strip() for c in row["active_countries_pipe"].split("|") if c.strip() and c.strip() != "*")
        if (not active_perimeters or not active_countries) and not issues:
            issues.append("[GLOBAL-ARC-30] I1: Empty active_perimeters or active_countries in perimeters_toi_cfg.csv.")

    # I2 & I3: OSM PBF bijection (required per-perimeter coverage + zero orphan enabled PBF)
    if has_perims and "osm_sources_cfg.csv" in csv_rows:
        osm_by_bundle: Dict[str, Set[str]] = {}
        for r in csv_rows["osm_sources_cfg.csv"]:
            if "enabled" in r and r["enabled"].strip().lower() != "true":
                continue
            b_id, c_iso = r["osm_bundle_id"].strip(), r["country_iso2"].strip()
            osm_by_bundle.setdefault(b_id, set()).add(c_iso)
            src_id = r["osm_source_id"].strip() if "osm_source_id" in r else f"{b_id}:{c_iso}"
            if scoped_toi is None and (b_id not in active_bundles or (c_iso != "*" and c_iso not in active_countries)):
                issues.append(f"[GLOBAL-ARC-30] I3: Orphan enabled OSM source '{src_id}' (bundle='{b_id}', country='{c_iso}').")
            elif scoped_toi is not None and b_id in active_bundles and c_iso != "*" and c_iso not in active_countries:
                issues.append(f"[GLOBAL-ARC-30] I3: OSM source '{src_id}' country '{c_iso}' outside TOI '{scoped_toi}' countries.")
        for p in selected_perims:
            b_id = p["osm_bundle_id"].strip()
            req_c = {c.strip() for c in p["active_countries_pipe"].split("|") if c.strip() and c.strip() != "*"}
            b_countries = osm_by_bundle[b_id] if b_id in osm_by_bundle else set()
            miss_c = [] if "*" in b_countries else sorted(req_c - b_countries)
            if miss_c:
                issues.append(f"[GLOBAL-ARC-30] I2: Active perimeter '{p['toi_slug'].strip()}' (osm_bundle_id='{b_id}') missing enabled PBF countries in osm_sources_cfg.csv: {miss_c}")

    # I4 & I9: GTFS profiles <-> perimeters <-> prune polygons coherence
    prof_by_id: Dict[str, Mapping[str, str]] = {}
    poly_by_scope = {r["prune_polygon_scope"].strip(): r for r in csv_rows["gtfs_prune_polygons_cfg.csv"] if "prune_polygon_scope" in r} if "gtfs_prune_polygons_cfg.csv" in csv_rows else None
    if "gtfs_profiles_cfg.csv" in csv_rows:
        prof_by_id = {r["profile_id"].strip(): r for r in csv_rows["gtfs_profiles_cfg.csv"] if "profile_id" in r}
        if has_perims:
            for p in selected_perims:
                p_slug, p_prof, p_bundle = p["toi_slug"].strip(), p["default_gtfs_profile"].strip(), p["osm_bundle_id"].strip()
                req_c = {c.strip() for c in p["active_countries_pipe"].split("|") if c.strip() and c.strip() != "*"}
                if p_prof not in prof_by_id:
                    issues.append(f"[GLOBAL-ARC-30] I4: Active perimeter '{p_slug}' references unknown default_gtfs_profile '{p_prof}'.")
                    continue
                g = prof_by_id[p_prof]
                if "enabled" in g and g["enabled"].strip().lower() != "true":
                    issues.append(f"[GLOBAL-ARC-30] I4: Active perimeter '{p_slug}' references disabled default_gtfs_profile '{p_prof}'.")
                if "osm_bundle_id" in g and g["osm_bundle_id"].strip() != p_bundle:
                    issues.append(f"[GLOBAL-ARC-30] I4: Perimeter '{p_slug}' osm_bundle_id='{p_bundle}' != profile '{p_prof}' osm_bundle_id='{g['osm_bundle_id'].strip()}'.")
                if "country_iso2" in g and g["country_iso2"].strip() not in (req_c | {"*"}):
                    issues.append(f"[GLOBAL-ARC-30] I4: Profile '{p_prof}' country_iso2='{g['country_iso2'].strip()}' outside perimeter '{p_slug}'.")
                if poly_by_scope is not None and "prune_polygon_scope" in g:
                    sc = g["prune_polygon_scope"].strip()
                    if sc not in poly_by_scope or ("enabled" in poly_by_scope[sc] and poly_by_scope[sc]["enabled"].strip().lower() != "true"):
                        issues.append(f"[GLOBAL-ARC-30] I4: Profile '{p_prof}' prune_polygon_scope '{sc}' missing or disabled.")
                    elif "country_iso2" in poly_by_scope[sc] and poly_by_scope[sc]["country_iso2"].strip() not in (req_c | {"*"}):
                        issues.append(f"[GLOBAL-ARC-30] I4: Polygon '{sc}' country_iso2 outside perimeter '{p_slug}'.")
            if scoped_toi is None:
                for pid, g in sorted(prof_by_id.items()):
                    if "enabled" in g and g["enabled"].strip().lower() != "true":
                        continue
                    if "osm_bundle_id" in g and g["osm_bundle_id"].strip() not in active_bundles:
                        issues.append(f"[GLOBAL-ARC-30] I9: Enabled GTFS profile '{pid}' references inactive osm_bundle_id '{g['osm_bundle_id'].strip()}'.")
                    if "country_iso2" in g and g["country_iso2"].strip() not in (active_countries | {"*"}):
                        issues.append(f"[GLOBAL-ARC-30] I9: Enabled GTFS profile '{pid}' country_iso2 outside active_countries.")
                    if poly_by_scope is not None and "prune_polygon_scope" in g:
                        sc = g["prune_polygon_scope"].strip()
                        if sc not in poly_by_scope or ("enabled" in poly_by_scope[sc] and poly_by_scope[sc]["enabled"].strip().lower() != "true"):
                            issues.append(f"[GLOBAL-ARC-30] I9: Enabled GTFS profile '{pid}' prune_polygon_scope '{sc}' missing or disabled.")

    # I5 & I6: GTFS operators direct + inverse bijection (k countries <-> k GTFS) & temporal validity window
    enabled_gtfs_rows: List[Mapping[str, str]] = []
    enabled_gtfs_ops: Set[str] = set()
    if has_gtfs:
        for r in csv_rows["gtfs_sources_cfg.csv"]:
            if "operator_name" not in r or ("enabled" in r and r["enabled"].strip().lower() != "true"):
                continue
            enabled_gtfs_rows.append(r)
            enabled_gtfs_ops.add(r["operator_name"].strip())
            if not has_perims or "country_iso2" not in r or r["country_iso2"].strip() in (active_countries | {"*"}):
                active_operators.add(r["operator_name"].strip())
        if has_perims:
            if scoped_toi is None:
                bad_gtfs_c = sorted(f"{r['operator_name'].strip()}({r['country_iso2'].strip()})" for r in enabled_gtfs_rows if "country_iso2" in r and r["country_iso2"].strip() != "*" and r["country_iso2"].strip() not in active_countries)
                if bad_gtfs_c:
                    issues.append(f"[GLOBAL-ARC-30] I5: Active GTFS operators outside active_countries ({sorted(active_countries)}): {bad_gtfs_c}")
            missing_gtfs_c = [c for c in sorted(active_countries) if not any(("country_iso2" not in r or r["country_iso2"].strip() in (c, "*")) for r in enabled_gtfs_rows)]
            if missing_gtfs_c:
                issues.append(f"[GLOBAL-ARC-30] I5: Active countries missing enabled GTFS operator (k<->k bijection broken): {missing_gtfs_c}")
            if prof_by_id:
                for p in selected_perims:
                    p_prof = p["default_gtfs_profile"].strip()
                    if p_prof not in prof_by_id or ("enabled" in prof_by_id[p_prof] and prof_by_id[p_prof]["enabled"].strip().lower() != "true"):
                        continue
                    ref_date = prof_by_id[p_prof]["transit_reference_date"].strip() if "transit_reference_date" in prof_by_id[p_prof] else ""
                    for o in enabled_gtfs_rows:
                        if not ref_date or "valid_from" not in o or "valid_to" not in o:
                            continue
                        fb = o["fallback_release_tag"].strip() if "fallback_release_tag" in o else "NONE"
                        if fb == "NONE" and not (o["valid_from"].strip() <= ref_date <= o["valid_to"].strip()):
                            issues.append(f"[GLOBAL-ARC-30] I6: Operator '{o['operator_name'].strip()}' validity [{o['valid_from'].strip()}..{o['valid_to'].strip()}] excludes profile '{p_prof}' date '{ref_date}'.")

    # I7: TRANSIT_STOP bidirectional bijection on routing_tuples_cfg.csv & wide_isochrone_tuples_cfg.csv
    ref_ops = active_operators if scoped_toi is not None else enabled_gtfs_ops
    for fname in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
        if has_gtfs and fname in csv_rows and csv_rows[fname] and "entity_role" in csv_rows[fname][0] and "primary_cat" in csv_rows[fname][0]:
            t_act = [r for r in csv_rows[fname] if r["entity_role"].strip() == "TRANSIT_STOP" and ("enabled" not in r or r["enabled"].strip().lower() == "true")]
            t_ops = {r["primary_cat"].strip() for r in t_act}
            if fname == "routing_tuples_cfg.csv":
                active_transit_tuples = {r["tuple_slug"].strip() for r in t_act if "tuple_slug" in r and r["primary_cat"].strip() in active_operators}
            if (bad_ops := sorted(ref_ops - t_ops)):
                issues.append(f"[GLOBAL-ARC-30] I7: FK violation gtfs_sources_cfg.operator_name (enabled=true) -> {fname} TRANSIT_STOP.primary_cat (enabled=true): {bad_ops}")
            if scoped_toi is None and (orphans := sorted(r["tuple_slug"].strip() for r in t_act if r["primary_cat"].strip() not in enabled_gtfs_ops)):
                issues.append(f"[GLOBAL-ARC-30] I7: FK violation {fname} TRANSIT_STOP (enabled=true) -> gtfs_sources_cfg.operator_name (enabled=true): {orphans}")
    if "routing_tuples_cfg.csv" in csv_rows and "wide_isochrone_tuples_cfg.csv" in csv_rows:
        rt_r, wi_r = csv_rows["routing_tuples_cfg.csv"], csv_rows["wide_isochrone_tuples_cfg.csv"]
        if rt_r and wi_r and "entity_role" in rt_r[0] and "enabled" in rt_r[0] and "entity_role" in wi_r[0] and "enabled" in wi_r[0]:
            if {r["tuple_slug"].strip(): r["enabled"].strip().lower() for r in rt_r if r["entity_role"].strip() == "TRANSIT_STOP"} != {r["tuple_slug"].strip(): r["enabled"].strip().lower() for r in wi_r if r["entity_role"].strip() == "TRANSIT_STOP"}:
                issues.append("[GLOBAL-ARC-30] I7: TRANSIT_STOP enabled parity mismatch between routing_tuples_cfg.csv and wide_isochrone_tuples_cfg.csv")

    # I8: Active countries coverage in division_levels_cfg.csv (levels 2..5) & targets_0d_hygiene_cfg.csv
    if has_perims and active_countries:
        if "division_levels_cfg.csv" in csv_rows:
            for c in sorted(active_countries):
                lvls = {int(r["hierarchy_level"].strip()) for r in csv_rows["division_levels_cfg.csv"] if "country_iso2" in r and r["country_iso2"].strip() in (c, "*") and ("enabled" not in r or r["enabled"].strip().lower() == "true")}
                if (miss_l := sorted({2, 3, 4, 5} - lvls)):
                    issues.append(f"[GLOBAL-ARC-30] I8: Country '{c}' missing division_levels_cfg.csv hierarchy levels {miss_l}.")
        if "targets_0d_hygiene_cfg.csv" in csv_rows:
            for c in sorted(active_countries):
                if not any("country_iso2" in r and r["country_iso2"].strip() in (c, "*") and ("enabled" not in r or r["enabled"].strip().lower() == "true") for r in csv_rows["targets_0d_hygiene_cfg.csv"]):
                    issues.append(f"[GLOBAL-ARC-30] I8: Country '{c}' has no enabled rule in targets_0d_hygiene_cfg.csv.")

    return {
        "active_perimeters": active_perimeters, "active_countries": active_countries,
        "active_bundles": active_bundles, "active_gtfs_profiles": active_gtfs_profiles,
        "active_operators": active_operators, "active_transit_tuples": active_transit_tuples, "issues": issues,
    }


def resolve_toi_context(
    config: Mapping[str, Any],
    toi_slug: Optional[str] = None,
    require_enabled: bool = True,
) -> Optional[Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] [GLOBAL-ARC-25] Single Fail-Fast resolver for perimeters_toi_cfg.csv (zero silent INI fallback)."""
    if "global.perimeters_toi_cfg_csv" not in config:
        return None
    csv_path = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Configured perimeters_toi_cfg_csv not found: '{csv_path.as_posix()}'.")
    target_slug = (toi_slug if toi_slug is not None else str(config["global.active_toi"])).strip().strip('"').strip("'")
    from core.utils.config.toi_ring_resolver import parse_toi_ring_slug, resolve_toi_ring_spec
    if parse_toi_ring_slug(target_slug, config=config) is not None:
        return resolve_toi_ring_spec(config, target_slug, require_enabled=require_enabled)
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    for raw in csv.DictReader(lines):
        if raw["toi_slug"].strip() != target_slug:
            continue
        enabled = raw["enabled"].strip().lower() == "true"
        if require_enabled and not enabled:
            raise ValueError(f"[GLOBAL-DEF-TOI] [GLOBAL-ARC-25] Perimeter '{target_slug}' is disabled (enabled=false) in '{csv_path.as_posix()}'.")
        metric_crs = raw["metric_crs"].strip()
        if metric_crs not in ALLOWED_METRIC_CRS:
            raise ValueError(f"[GLOBAL-ARC-10] [GLOBAL-DEF-TOI] Unsupported metric_crs '{metric_crs}' for perimeter '{target_slug}'.")
        halo_buffer_km = float(raw["halo_buffer_km"].strip())
        if halo_buffer_km < 0.0:
            raise ValueError(f"[GLOBAL-DEF-TOI] Negative halo_buffer_km={halo_buffer_km} for perimeter '{target_slug}'.")
        try: scale_order = int(raw["scale_order"].strip())
        except (KeyError, ValueError) as exc: raise ValueError(f"[GLOBAL-DEF-TOI] Invalid scale_order for perimeter '{target_slug}': {exc}") from exc
        if not (1 <= scale_order <= 6):
            raise ValueError(f"[GLOBAL-DEF-TOI] Out-of-range scale_order={scale_order} (expected 1..6) for perimeter '{target_slug}'.")
        min_lon, min_lat, max_lon, max_lat = float(raw["min_lon"].strip()), float(raw["min_lat"].strip()), float(raw["max_lon"].strip()), float(raw["max_lat"].strip())
        ac_pipe = raw["active_countries_pipe"].strip()
        return {
            "toi_slug": target_slug, "min_lon": min_lon, "min_lat": min_lat, "max_lon": max_lon, "max_lat": max_lat,
            "bbox": [min_lon, min_lat, max_lon, max_lat], "active_countries_pipe": ac_pipe,
            "active_countries": [c.strip() for c in ac_pipe.split("|") if c.strip()],
            "default_country_iso2": raw["default_country_iso2"].strip(), "default_region_scope": raw["default_region_scope"].strip(),
            "metric_crs": metric_crs, "halo_buffer_km": halo_buffer_km,
            "central_hub_lat": float(raw["central_hub_lat"].strip()), "central_hub_lon": float(raw["central_hub_lon"].strip()),
            "valhalla_probe_origin_lat": float(raw["valhalla_probe_origin_lat"].strip()), "valhalla_probe_origin_lon": float(raw["valhalla_probe_origin_lon"].strip()),
            "valhalla_probe_target_lat": float(raw["valhalla_probe_target_lat"].strip()), "valhalla_probe_target_lon": float(raw["valhalla_probe_target_lon"].strip()),
            "osm_bundle_id": raw["osm_bundle_id"].strip(), "default_gtfs_profile": raw["default_gtfs_profile"].strip(),
            "scale_order": scale_order, "enabled": enabled,
        }
    if require_enabled:
        raise ValueError(f"[GLOBAL-DEF-TOI] [GLOBAL-ARC-25] Unknown perimeter '{target_slug}' in '{csv_path.as_posix()}'.")
    return None


def resolve_osm_bundle_pbfs(
    config: Mapping[str, Any],
    bundle_id: Optional[str] = None,
) -> Tuple[str, List[Dict[str, str]], List[Path]]:
    """[REG-VAL-11] [GLOBAL-ARC-25] Single SSOT resolver for osm_sources_cfg.csv returning (bundle_id, rows, pbf_paths)."""
    target_bundle = bundle_id.strip() if (bundle_id is not None and bundle_id.strip()) else str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
    osm_pbf_path = Path(str(config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
    if "global.osm_sources_cfg_csv" not in config or not str(config["global.osm_sources_cfg_csv"]).strip():
        return target_bundle, [], [osm_pbf_path]
    cfg_p = Path(str(config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'"))
    if not cfg_p.is_file():
        raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-25] Missing osm_sources_cfg CSV: {cfg_p}")
    reader = csv.DictReader([ln for ln in cfg_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    if reader.fieldnames is None or not set(_OSM_SOURCES_COLS).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Invalid columns in {cfg_p}: expected {_OSM_SOURCES_COLS}")
    rows: List[Dict[str, str]] = []
    for r_osm in reader:
        for col in _OSM_SOURCES_COLS:
            if r_osm[col] is None or not r_osm[col].strip():
                raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Empty value in column '{col}' of {cfg_p}")
        if r_osm["osm_bundle_id"].strip() == target_bundle and r_osm["enabled"].strip().lower() == "true":
            if "/" not in r_osm["geofabrik_region"].strip():
                raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Invalid geofabrik_region '{r_osm['geofabrik_region']}' in {cfg_p}")
            rows.append(dict(r_osm))
    if not rows:
        raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Unknown or disabled active_osm_bundle '{target_bundle}' in {cfg_p}")
    rows.sort(key=lambda r: (int(r["merge_order"].strip()), r["osm_source_id"].strip()))
    pbf_paths = resolve_infra_prepared_osm_pbf(config, target_bundle, rows, osm_pbf_path)
    return target_bundle, rows, pbf_paths


def resolve_toi_active_operators(
    config: Mapping[str, Any],
    toi_slug: Optional[str] = None,
) -> Set[str]:
    """[REG-GTFS-01] [GLOBAL-ARC-30] Resolves enabled GTFS operators scoped to active TOI countries."""
    if toi_slug is not None:
        spec = resolve_toi_context(config, toi_slug=toi_slug, require_enabled=False)
        countries = {str(c).strip() for c in spec["active_countries"]} if spec is not None else set()
    else:
        countries = {str(c).strip() for c in config["global.active_countries"]}
    csv_path = Path(str(config["global.gtfs_sources_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(
            f"[GLOBAL-ARC-25] [REG-GTFS-01] Configured gtfs_sources_cfg_csv not found: '{csv_path.as_posix()}'."
        )
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return {
        r["operator_name"].strip()
        for r in csv.DictReader(lines)
        if r["enabled"].strip().lower() == "true" and (not countries or r["country_iso2"].strip() in (countries | {"*"}))
    }
