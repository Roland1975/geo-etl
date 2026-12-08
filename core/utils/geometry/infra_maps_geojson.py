# core/utils/geometry/infra_maps_geojson.py

import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple
import duckdb
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
from shapely import geometry as shapely_geom, wkt as shapely_wkt

from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.geometry.halo_envelope import compute_halo_bbox
from core.utils.geometry.toi_country_clip import build_effective_toi_polygon_wkt

logger = logging.getLogger(__name__)
_PROFILE_COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#9467bd", "#17becf", "#8c564b")
_CRESCENDO_COLORS: Dict[int, str] = {1: "#e41a1c", 2: "#ff7f00", 3: "#984ea3", 4: "#377eb8", 5: "#4daf4a", 6: "#17becf"}


def build_profiles_bboxes_geojson(config: Mapping[str, Any]) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [REG-VAL-11] Builds 01_profiles_bboxes.geojson (RFC 7946 OGC:CRS84) for active GTFS profiles."""
    from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, load_gtfs_profiles_cfg
    from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
    profiles = load_gtfs_profiles_cfg(config)
    active_profs = sorted(((pid, p) for pid, p in profiles.items() if p["enabled"]), key=lambda item: item[0])
    features: List[Dict[str, Any]] = []
    for idx, (pid, prof) in enumerate(active_profs):
        sim_cfg = dict(config)
        sim_cfg["global.active_gtfs_profile"], sim_cfg["global.active_osm_bundle"] = pid, str(prof["osm_bundle_id"])
        try:
            gtfs_hash, _ = compute_gtfs_bundle_fingerprint(sim_cfg, profile_id_override=pid)
            tiles_hash, _ = compute_valhalla_graph_fingerprint(sim_cfg)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError) as exc:
            logger.warning(f"[TOOL-DEVEX-02] Fingerprint unavailable for profile '{pid}': {exc}")
            gtfs_hash, tiles_hash = "UNAVAILABLE", "UNAVAILABLE"
        poly = shapely_wkt.loads(str(prof["polygon_wkt"]))
        bounds, col = [round(float(v), 6) for v in poly.bounds], _PROFILE_COLORS[idx % len(_PROFILE_COLORS)]
        features.append({
            "type": "Feature", "geometry": shapely_geom.mapping(poly),
            "properties": {
                "layer": "profile_prune_polygon", "title": pid, "profile_id": pid,
                "osm_bundle_id": str(prof["osm_bundle_id"]), "prune_polygon_scope": str(prof["prune_polygon_scope"]),
                "transit_reference_date": str(prof["transit_reference_date"]), "transit_reference_time": str(prof["transit_reference_time"]),
                "stop_times_window": str(prof["stop_times_window"]), "tiles_hash": tiles_hash, "gtfs_bundle_hash": gtfs_hash,
                "bbox": bounds, "stroke": col, "stroke-width": 2.5 if idx == 0 else 2.0, "fill": col, "fill-opacity": 0.10 if idx == 0 else 0.0,
            },
        })
    return {"type": "FeatureCollection", "features": features}


def build_toi_perimeters_crescendo_geojson(
    config: Mapping[str, Any], conn: Optional[duckdb.DuckDBPyConnection] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [GLOBAL-DEF-TOI] Builds 02_toi_perimeters_crescendo.geojson with Crescendo palette & admin clip."""
    csv_path = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[TOOL-DEVEX-02] Missing perimeters_toi_cfg_csv: '{csv_path.as_posix()}'.")
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    specs: List[Dict[str, Any]] = []
    for raw in csv.DictReader(lines):
        if raw["enabled"].strip().lower() == "true":
            spec = resolve_toi_context(config, toi_slug=raw["toi_slug"].strip(), require_enabled=False)
            if spec is not None:
                specs.append(spec)
    specs.sort(key=lambda s: (int(s["scale_order"]), str(s["toi_slug"])))

    area_expr: Optional[str] = None
    if conn is not None and "global.overture_base_dir" in config:
        act_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")) / "active"
        cands = sorted(act_dir.glob("*/raw_divisions_division_area_*.parquet")) if act_dir.is_dir() else []
        picked = next((p for pref in ("benelux_border_corridor", "belgium") for p in cands if p.parent.name == pref), cands[0] if cands else None)
        if picked is not None:
            try:
                p_sql = picked.as_posix().replace("'", "''")
                conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS tmp_infra_maps_country_areas AS SELECT * FROM read_parquet('{p_sql}') WHERE LOWER(TRIM(CAST(subtype AS VARCHAR))) = 'country'")
                area_expr = "tmp_infra_maps_country_areas"
            except (duckdb.Error, OSError) as exc:
                logger.warning(f"[TOOL-DEVEX-02] Country area clip unavailable: {exc}")

    features: List[Dict[str, Any]] = []
    for spec in specs:
        so, slug = int(spec["scale_order"]), str(spec["toi_slug"])
        col = _CRESCENDO_COLORS[so] if so in _CRESCENDO_COLORS else "#377eb8"
        bbox, halo_km = [float(v) for v in spec["bbox"]], float(spec["halo_buffer_km"])
        bp: Dict[str, Any] = {
            "toi_slug": slug, "scale_order": so, "metric_crs": str(spec["metric_crs"]), "halo_buffer_km": halo_km,
            "active_countries": list(spec["active_countries"]), "osm_bundle_id": str(spec["osm_bundle_id"]),
            "default_gtfs_profile": str(spec["default_gtfs_profile"]),
        }
        features.append({
            "type": "Feature", "geometry": shapely_geom.mapping(shapely_geom.box(*bbox)),
            "properties": {**bp, "layer": "toi_bbox", "title": f"S{so}:{slug}", "stroke": col, "stroke-width": 2.0, "fill": col, "fill-opacity": 0.10},
        })
        if halo_km > 0.0:
            features.append({
                "type": "Feature", "geometry": shapely_geom.mapping(shapely_geom.box(*compute_halo_bbox(bbox, halo_km))),
                "properties": {**bp, "layer": "toi_halo_bbox", "title": f"S{so}:{slug}:halo", "stroke": col, "stroke-width": 1.5, "fill": col, "fill-opacity": 0.05},
            })
        if conn is not None and area_expr is not None:
            try:
                t_wkt, h_wkt, _, is_rect = build_effective_toi_polygon_wkt(conn, area_expr, bbox, spec["active_countries"], halo_km, str(spec["metric_crs"]))
                if not is_rect:
                    t_poly = shapely_wkt.loads(t_wkt).simplify(0.0005, preserve_topology=True)
                    features.append({
                        "type": "Feature", "geometry": shapely_geom.mapping(t_poly),
                        "properties": {**bp, "layer": "toi_admin_polygon", "title": f"S{so}:{slug}:admin", "stroke": col, "stroke-width": 2.5, "fill": col, "fill-opacity": 0.18},
                    })
                    if halo_km > 0.0:
                        h_poly = shapely_wkt.loads(h_wkt).simplify(0.0005, preserve_topology=True)
                        features.append({
                            "type": "Feature", "geometry": shapely_geom.mapping(h_poly),
                            "properties": {**bp, "layer": "toi_halo_admin_polygon", "title": f"S{so}:{slug}:halo_admin", "stroke": col, "stroke-width": 1.5, "fill": col, "fill-opacity": 0.08},
                        })
            except (duckdb.Error, ValueError, OSError) as exc:
                logger.warning(f"[TOOL-DEVEX-02] Admin polygon clip fallback for TOI '{slug}': {exc}")
    return {"type": "FeatureCollection", "features": features}


def build_profile_coverage_geojson(
    config: Mapping[str, Any], profile_id_override: Optional[str] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [REG-VAL-11] Builds 03_<profile_id>__<tiles_hash>_coverage.geojson with H3 Res 6 tile status (v3-first + v2 fallback)."""
    from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
    from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
    from core.utils.execution.exec_valhalla_h3_coverage import compute_profile_required_h3_res6
    from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
    from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths

    norm_prof = profile_id_override.strip().strip('"').strip("'") if (profile_id_override is not None and profile_id_override.strip()) else None
    prof = resolve_active_gtfs_profile(config, profile_id_override=norm_prof)
    eff_cfg = dict(config)
    eff_cfg["global.active_gtfs_profile"], eff_cfg["global.active_osm_bundle"] = str(prof["profile_id"]), str(prof["osm_bundle_id"])
    v3_info, v2_info = resolve_valhalla_v3_cache_paths(eff_cfg), resolve_valhalla_cache_paths(eff_cfg)
    sh_iso_parts, tr_iso_parts = list_h3_res6_partitions(Path(v3_info["shared_isochrones_dir"])), list_h3_res6_partitions(Path(v3_info["transit_isochrones_dir"]))
    v3_edges, v3_macro, v3_probes = list_h3_res6_partitions(Path(v3_info["edges_res11_dir"])), list_h3_res6_partitions(Path(v3_info["macro_edges_res9_dir"])), list_h3_res6_partitions(Path(v3_info["transit_probes_res9_dir"]))
    v3_cm_path, v3_pm_path = Path(v3_info["manifest_path"]), Path(v3_info["profile_manifest_path"])
    has_v3 = v3_cm_path.is_file() or v3_pm_path.is_file() or bool(sh_iso_parts or tr_iso_parts or v3_edges or v3_macro or v3_probes)

    sh_meta: Dict[str, Any] = {}
    tr_meta: Dict[str, Any] = {}
    tiles_meta: Dict[str, Any] = {}
    meta_specs: Tuple[Tuple[Path, str, Dict[str, Any]], ...]
    if has_v3:
        pid, th, gh, osm_gh = str(v3_info["profile_id"]), str(v3_info["tiles_hash"]), str(v3_info["gtfs_bundle_hash"]), str(v3_info["osm_graph_hash"])
        cache_layout, frame_extra = "h3_res6_v3", {"osm_graph_hash": osm_gh}
        edges_parts, macro_parts, probes_parts, iso_parts = v3_edges, v3_macro, v3_probes, {**sh_iso_parts, **tr_iso_parts}
        meta_specs = ((v3_cm_path, "shared_isochrones", sh_meta), (v3_pm_path, "transit_isochrones", tr_meta))
    else:
        pid, th, gh = str(v2_info["profile_id"]), str(v2_info["tiles_hash"]), str(v2_info["gtfs_bundle_hash"])
        cache_layout, frame_extra = str(v2_info["cache_layout"]), {}
        iso_parts, edges_parts = list_h3_res6_partitions(Path(v2_info["isochrones_res9_dir"])), list_h3_res6_partitions(Path(v2_info["edges_res11_dir"]))
        macro_parts, probes_parts = list_h3_res6_partitions(Path(v2_info["macro_edges_res9_dir"])), list_h3_res6_partitions(Path(v2_info["transit_probes_res9_dir"]))
        meta_specs = ((Path(v2_info["profile_manifest_path"]), "valhalla_isochrones_res9", tiles_meta),)
    for mp_p, tbl_k, dst_m in meta_specs:
        if mp_p.is_file():
            try:
                doc = json.loads(mp_p.read_text(encoding="utf-8"))
                tbl = doc["tables"][tbl_k] if (isinstance(doc, dict) and "tables" in doc and isinstance(doc["tables"], dict) and tbl_k in doc["tables"]) else None
                if isinstance(tbl, dict) and "tiles" in tbl and isinstance(tbl["tiles"], dict): dst_m.update(tbl["tiles"])
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                logger.warning(f"[TOOL-DEVEX-02] Could not read manifest '{mp_p.as_posix()}': {exc}")

    features: List[Dict[str, Any]] = [{
        "type": "Feature", "geometry": shapely_geom.mapping(shapely_wkt.loads(str(prof["polygon_wkt"]))),
        "properties": {
            "layer": "profile_frame", "title": f"{pid} ({th})", "profile_id": pid, "tiles_hash": th, "gtfs_bundle_hash": gh,
            "osm_bundle_id": str(prof["osm_bundle_id"]), "cache_layout": cache_layout, **frame_extra,
            "stroke": "#1f77b4", "stroke-width": 2.5, "fill": "#1f77b4", "fill-opacity": 0.05,
        },
    }]
    req_tiles: Set[str] = set(compute_profile_required_h3_res6(eff_cfg, profile_id_override=pid))
    cached_tiles = set(iso_parts) | set(edges_parts) | set(macro_parts) | set(probes_parts)
    for t_hex in sorted(cached_tiles | req_tiles):
        ring = [[round(float(lon), 6), round(float(lat), 6)] for lat, lon in h3_int.cell_to_boundary(h3_int.str_to_int(t_hex))]
        ring.append(ring[0])
        if t_hex in cached_tiles:
            if has_v3:
                in_sh, in_tr = t_hex in sh_iso_parts, t_hex in tr_iso_parts
                sm = sh_meta[t_hex] if (t_hex in sh_meta and isinstance(sh_meta[t_hex], dict)) else {}
                tm = tr_meta[t_hex] if (t_hex in tr_meta and isinstance(tr_meta[t_hex], dict)) else {}
                sh_ok, tr_ok = ("status" in sm and sm["status"] == "complete"), ("status" in tm and tm["status"] == "complete")
                status = "complete" if (sh_ok and tr_ok) else ("partial" if (sh_ok or tr_ok) else ("present" if (in_sh or in_tr) else "edges_only"))
                rows = (int(sm["rows"]) if "rows" in sm else (int(pq.read_metadata(sh_iso_parts[t_hex].as_posix()).num_rows) if in_sh else 0)) + (int(tm["rows"]) if "rows" in tm else (int(pq.read_metadata(tr_iso_parts[t_hex].as_posix()).num_rows) if in_tr else 0))
                size_b = (int(sm["size_bytes"]) if "size_bytes" in sm else (int(sh_iso_parts[t_hex].stat().st_size) if in_sh else 0)) + (int(tm["size_bytes"]) if "size_bytes" in tm else (int(tr_iso_parts[t_hex].stat().st_size) if in_tr else 0))
                r8 = max(int(sm["origins_r8"]) if "origins_r8" in sm else 0, int(tm["origins_r8"]) if "origins_r8" in tm else 0)
                r9 = max(int(sm["origins_r9"]) if "origins_r9" in sm else 0, int(tm["origins_r9"]) if "origins_r9" in tm else 0)
            else:
                tm = tiles_meta[t_hex] if (t_hex in tiles_meta and isinstance(tiles_meta[t_hex], dict)) else {}
                status = str(tm["status"]) if "status" in tm else ("present" if t_hex in iso_parts else "edges_only")
                rows = int(tm["rows"]) if "rows" in tm else (int(pq.read_metadata(iso_parts[t_hex].as_posix()).num_rows) if t_hex in iso_parts else 0)
                size_b = int(tm["size_bytes"]) if "size_bytes" in tm else (int(iso_parts[t_hex].stat().st_size) if t_hex in iso_parts else 0)
                r8, r9 = (int(tm["origins_r8"]) if "origins_r8" in tm else 0), (int(tm["origins_r9"]) if "origins_r9" in tm else 0)
            style = {"fill": "#2ca02c", "fill-opacity": 0.45 if status == "complete" else 0.25, "stroke": "#1b7837", "stroke-width": 1.0}
            layer = "h3_res6_cached"
        else:
            status, rows, size_b, r8, r9, layer = "missing", 0, 0, 0, 0, "h3_res6_missing"
            style = {"fill": "#d62728", "fill-opacity": 0.22, "stroke": "#a50f15", "stroke-width": 0.8}
        v3_props = {"shared_iso": t_hex in sh_iso_parts, "transit_iso": t_hex in tr_iso_parts} if has_v3 else {}
        features.append({
            "type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {
                "layer": layer, "title": t_hex, "h3_res6": t_hex, "status": status, "rows": rows, "size_bytes": size_b,
                "origins_r8": r8, "origins_r9": r9, "edges_r11": t_hex in edges_parts, "macro_r9": t_hex in macro_parts,
                "probes_r9": t_hex in probes_parts, "iso_r9": t_hex in iso_parts, **v3_props, "profile_id": pid, "tiles_hash": th,
                "gtfs_bundle_hash": gh, **style,
            },
        })
    return {"type": "FeatureCollection", "features": features}


def build_osm_and_overture_footprints_geojson(
    config: Mapping[str, Any], conn: Optional[duckdb.DuckDBPyConnection] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [GLOBAL-ARC-32] Builds 04_osm_and_overture_footprints.geojson (OSM, Overture, TOI admin & halos)."""
    buckets: Dict[str, List[Dict[str, Any]]] = {"halo": [], "admin": [], "bbox": []}
    try: prep = load_infra_prepared_manifest(config)
    except (ValueError, OSError) as exc:
        logger.warning(f"[TOOL-DEVEX-02] Could not load infra prepared manifest: {exc}")
        prep = None
    if isinstance(prep, dict) and "bbox" in prep and isinstance(prep["bbox"], (list, tuple)) and len(prep["bbox"]) == 4:
        buckets["bbox"].append({
            "type": "Feature", "geometry": shapely_geom.mapping(shapely_geom.box(*[float(v) for v in prep["bbox"]])),
            "properties": {
                "layer": "osm_prepared_bbox", "title": f"OSM prepared ({prep['drop_id'] if 'drop_id' in prep else 'active'})",
                "drop_id": str(prep["drop_id"]) if "drop_id" in prep else "", "osm_bundle_id": str(prep["osm_bundle_id"]) if "osm_bundle_id" in prep else "",
                "elected_reference_date": str(prep["elected_reference_date"]) if "elected_reference_date" in prep else "",
                "stroke": "#d95f02", "stroke-width": 3.0, "fill": "#d95f02", "fill-opacity": 0.0,
            },
        })
    if "global.overture_datalake_bbox" in config and isinstance(config["global.overture_datalake_bbox"], (list, tuple)) and len(config["global.overture_datalake_bbox"]) == 4:
        dl_bbox = [float(v) for v in config["global.overture_datalake_bbox"]]
        buckets["bbox"].append({
            "type": "Feature", "geometry": shapely_geom.mapping(shapely_geom.box(*dl_bbox)),
            "properties": {"layer": "overture_datalake_bbox", "title": "Overture Data Lake BBOX", "bbox": dl_bbox, "stroke": "#7570b3", "stroke-width": 2.5, "fill": "#7570b3", "fill-opacity": 0.0},
        })

    area_expr: Optional[str] = None
    if "global.overture_base_dir" in config:
        act_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")) / "active"
        if act_dir.is_dir():
            for mf in sorted(act_dir.glob("*/dataset_manifest.json")):
                try:
                    dm = json.loads(mf.read_text(encoding="utf-8"))
                    if isinstance(dm, dict) and "bbox" in dm and isinstance(dm["bbox"], (list, tuple)) and len(dm["bbox"]) == 4:
                        ds_name = str(dm["dataset"]) if "dataset" in dm else mf.parent.name
                        buckets["bbox"].append({
                            "type": "Feature", "geometry": shapely_geom.mapping(shapely_geom.box(*[float(v) for v in dm["bbox"]])),
                            "properties": {
                                "layer": "overture_dataset_bbox", "title": f"overture:{ds_name}", "release": str(dm["release"]) if "release" in dm else "",
                                "dataset": ds_name, "total_rows": int(dm["total_rows"]) if "total_rows" in dm else 0,
                                "stroke": "#1b9e77", "stroke-width": 1.8, "fill": "#1b9e77", "fill-opacity": 0.0,
                            },
                        })
                except (OSError, json.JSONDecodeError, ValueError) as exc:
                    logger.warning(f"[TOOL-DEVEX-02] Skipping invalid dataset manifest '{mf.as_posix()}': {exc}")
            if conn is not None:
                cands = sorted(act_dir.glob("*/raw_divisions_division_area_*.parquet"))
                picked = next((p for pref in ("benelux_border_corridor", "belgium") for p in cands if p.parent.name == pref), cands[0] if cands else None)
                if picked is not None:
                    try:
                        p_sql = picked.as_posix().replace("'", "''")
                        conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS tmp_infra_maps_country_areas AS SELECT * FROM read_parquet('{p_sql}') WHERE LOWER(TRIM(CAST(subtype AS VARCHAR))) = 'country'")
                        area_expr = "tmp_infra_maps_country_areas"
                    except (duckdb.Error, OSError) as exc:
                        logger.warning(f"[TOOL-DEVEX-02] Country area clip unavailable for footprints: {exc}")

    csv_path = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
    if csv_path.is_file():
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        for raw in csv.DictReader(lines):
            if raw["enabled"].strip().lower() != "true": continue
            spec = resolve_toi_context(config, toi_slug=raw["toi_slug"].strip(), require_enabled=False)
            if spec is None: continue
            slug, bbox, halo_km = str(spec["toi_slug"]), [float(v) for v in spec["bbox"]], float(spec["halo_buffer_km"])
            toi_geom, halo_geom = shapely_geom.box(*bbox), (shapely_geom.box(*compute_halo_bbox(bbox, halo_km)) if halo_km > 0.0 else None)
            if conn is not None and area_expr is not None:
                try:
                    t_wkt, h_wkt, _, is_rect = build_effective_toi_polygon_wkt(conn, area_expr, bbox, spec["active_countries"], halo_km, str(spec["metric_crs"]))
                    if not is_rect:
                        toi_geom = shapely_wkt.loads(t_wkt).simplify(0.0005, preserve_topology=True)
                        if halo_km > 0.0: halo_geom = shapely_wkt.loads(h_wkt).simplify(0.0005, preserve_topology=True)
                except (duckdb.Error, ValueError, OSError) as exc:
                    logger.warning(f"[TOOL-DEVEX-02] Footprints admin clip fallback for '{slug}': {exc}")
            buckets["admin"].append({
                "type": "Feature", "geometry": shapely_geom.mapping(toi_geom),
                "properties": {"layer": "toi_admin_polygon", "title": slug, "toi_slug": slug, "halo_buffer_km": halo_km, "stroke": "#e7298a", "stroke-width": 2.0, "fill": "#e7298a", "fill-opacity": 0.12},
            })
            if halo_geom is not None:
                buckets["halo"].append({
                    "type": "Feature", "geometry": shapely_geom.mapping(halo_geom),
                    "properties": {"layer": "toi_halo_envelope", "title": f"{slug}:halo", "toi_slug": slug, "halo_buffer_km": halo_km, "stroke": "#e7298a", "stroke-width": 1.2, "fill": "#e7298a", "fill-opacity": 0.05},
                })
    return {"type": "FeatureCollection", "features": buckets["halo"] + buckets["admin"] + buckets["bbox"]}
