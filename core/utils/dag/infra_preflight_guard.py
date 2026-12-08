# core/utils/dag/infra_preflight_guard.py

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.infra_country_guard import verify_toi_infra_coverage
from core.utils.dag.infra_pillars_guard import verify_infra_v3_pillars_preflight
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.geometry.halo_envelope import compute_halo_bbox

logger = logging.getLogger(__name__)
_REQUIRED_MANIFEST_KEYS = (
    "schema_version", "active_gtfs_profile", "gtfs_bundle_hash", "tiles_hash", "graph_hash",
    "osm_release", "transit_reference_date", "transit_reference_time", "active_artifacts",
)


@contextmanager
def infra_read_lock(config: Dict[str, Any], timeout_sec: float = 0.0) -> Iterator[Path]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] Acquires shared LOCK_SH preventing concurrent Valhalla tile swap."""
    with infra_swap_lock(resolve_infra_swap_lock_path(config), exclusive=False, timeout_sec=timeout_sec) as lp:
        yield lp


def _load_and_verify_infra_manifest(config: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-25] [REG-VAL-10] [REG-VAL-11] Verifies infra_v3 manifest, hashes, symlink & profile cache (v3-first)."""
    manifest_path = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
    if not manifest_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Missing INFRA manifest at {manifest_path.as_posix()}; run 'make infra'."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try: manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Invalid JSON in INFRA manifest {manifest_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    if not isinstance(manifest, dict) or any(k not in manifest for k in _REQUIRED_MANIFEST_KEYS):
        tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Malformed INFRA manifest {manifest_path.as_posix()}: missing required keys."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if manifest["schema_version"] != "infra_v3" or not isinstance(manifest["active_artifacts"], dict):
        tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Unsupported INFRA manifest schema_version={manifest['schema_version']!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)

    cache_info = resolve_valhalla_cache_paths(config)
    live_tiles_hash, live_bundle_hash, live_profile = str(cache_info["tiles_hash"]), str(cache_info["gtfs_bundle_hash"]), str(cache_info["profile_id"])
    live_osm_bundle = str(cache_info["osm_bundle_id"])
    live_ref_date, live_ref_time, live_osm_rel = str(cache_info["transit_reference_date"]), str(cache_info["transit_reference_time"]), str(config["global.osm_release"]).strip().strip('"').strip("'")
    cfg_osm_bundle = str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
    if cfg_osm_bundle != live_osm_bundle or ("osm_bundle_id" in manifest and str(manifest["osm_bundle_id"]) != live_osm_bundle):
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] OSM bundle drift: config={cfg_osm_bundle!r}, manifest={manifest.get('osm_bundle_id')!r}, profile={live_osm_bundle!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if str(manifest["tiles_hash"]) != live_tiles_hash or str(manifest["graph_hash"]) != live_tiles_hash:
        tagged_msg = f"[REG-VAL-10] [REG-VAL-11] Graph hash drift: manifest=({manifest['tiles_hash']}/{manifest['graph_hash']}) != live={live_tiles_hash}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if str(manifest["active_gtfs_profile"]) != live_profile:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-GEN-DAT-01] [REG-VAL-11] Active GTFS profile drift: manifest={manifest['active_gtfs_profile']!r} != live={live_profile!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if str(manifest["gtfs_bundle_hash"]) != live_bundle_hash:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] GTFS bundle hash drift: manifest={manifest['gtfs_bundle_hash']!r} != live={live_bundle_hash!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    for field, expected in (("osm_release", live_osm_rel), ("transit_reference_date", live_ref_date), ("transit_reference_time", live_ref_time)):
        if str(manifest[field]) != expected:
            tagged_msg = f"[REG-VAL-10] [REG-VAL-11] INFRA manifest drift on '{field}': {manifest[field]!r} != {expected!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)

    tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
    active_link = tiles_base / "active"
    if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != live_tiles_hash:
        tagged_msg = f"[REG-VAL-10] [REG-VAL-11] Valhalla active symlink desynchronized at {active_link.as_posix()} (expected -> {live_tiles_hash})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    tiles_manifest_p = tiles_base / live_tiles_hash / "valhalla_tiles_manifest.json"
    if not tiles_manifest_p.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Missing valhalla_tiles_manifest.json at {tiles_manifest_p.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try: tm_doc = json.loads(tiles_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Invalid valhalla_tiles_manifest.json {tiles_manifest_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    tm_hash = str(tm_doc["tiles_hash"]) if isinstance(tm_doc, dict) and "tiles_hash" in tm_doc else (str(tm_doc["graph_hash"]) if isinstance(tm_doc, dict) and "graph_hash" in tm_doc else "")
    if not isinstance(tm_doc, dict) or tm_hash != live_tiles_hash or ("graph_hash" in tm_doc and str(tm_doc["graph_hash"]) != live_tiles_hash):
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] valhalla_tiles_manifest tiles/graph_hash drift at {tiles_manifest_p.as_posix()} (expected {live_tiles_hash})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if "gtfs_bundle_hash" in tm_doc and str(tm_doc["gtfs_bundle_hash"]) != live_bundle_hash:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] valhalla_tiles_manifest gtfs_bundle_hash drift at {tiles_manifest_p.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)

    artifacts = manifest["active_artifacts"]
    is_v3 = str(manifest.get("v3_cache_layout") or manifest.get("cache_layout") or "").strip() == "h3_res6_v3"
    expected_pm: Tuple[Tuple[str, str], ...] = (
        ("schema_version", "infra_v3"), ("profile_id", live_profile), ("tiles_hash", live_tiles_hash),
        ("gtfs_bundle_hash", live_bundle_hash), ("transit_reference_date", live_ref_date), ("transit_reference_time", live_ref_time),
    )
    if is_v3:
        v3_info = resolve_valhalla_v3_cache_paths(config)
        live_osm_hash = str(v3_info["osm_graph_hash"])
        if str(manifest.get("osm_graph_hash") or "").strip() != live_osm_hash:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] OSM graph hash drift: manifest={manifest.get('osm_graph_hash')!r} != live={live_osm_hash!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        expected_cache_dir, expected_prof_dir = Path(v3_info["cache_dir"]), Path(v3_info["profile_cache_dir"])
        if "valhalla_v3_cache" in artifacts and Path(str(artifacts["valhalla_v3_cache"])).resolve() != expected_cache_dir.resolve():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] active_artifacts.valhalla_v3_cache drift: {artifacts['valhalla_v3_cache']!r} != {expected_cache_dir.as_posix()!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        cache_dir = Path(str(artifacts["valhalla_v3_cache"])) if "valhalla_v3_cache" in artifacts else expected_cache_dir
        if "valhalla_v3_profile_cache" in artifacts and Path(str(artifacts["valhalla_v3_profile_cache"])).resolve() != expected_prof_dir.resolve():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] active_artifacts.valhalla_v3_profile_cache drift: {artifacts['valhalla_v3_profile_cache']!r} != {expected_prof_dir.as_posix()!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        prof_manifest_p, pm_checks = Path(v3_info["profile_manifest_path"]), expected_pm + (("osm_graph_hash", live_osm_hash),)
    else:
        live_osm_hash = ""
        cache_dir = Path(str(artifacts["valhalla_cache"])) if "valhalla_cache" in artifacts else cache_info["cache_dir"]
        expected_prof_dir, prof_manifest_p, pm_checks = cache_info["profile_cache_dir"], cache_info["profile_manifest_path"], expected_pm

    cache_manifest_p = cache_dir / "cache_manifest.json"
    if not cache_manifest_p.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing cache_manifest.json at {cache_manifest_p.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try: cm_doc = json.loads(cache_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid cache_manifest.json {cache_manifest_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    cm_valid = isinstance(cm_doc, dict) and ("tiles_hash" not in cm_doc or str(cm_doc["tiles_hash"]) == live_tiles_hash) and ("gtfs_bundle_hash" not in cm_doc or str(cm_doc["gtfs_bundle_hash"]) == live_bundle_hash) and (
        (str(cm_doc.get("osm_graph_hash") or "").strip() == live_osm_hash and str(cm_doc.get("graph_fingerprint") or cm_doc.get("tiles_hash") or "").strip() == live_tiles_hash)
        if is_v3 else ("graph_fingerprint" in cm_doc and str(cm_doc["graph_fingerprint"]) == live_tiles_hash)
    )
    if not cm_valid:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] cache_manifest drift at {cache_manifest_p.as_posix()} (expected tiles_hash={live_tiles_hash}, gtfs_bundle_hash={live_bundle_hash})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if not is_v3 and "valhalla_profile_cache" in artifacts and Path(str(artifacts["valhalla_profile_cache"])).resolve() != expected_prof_dir.resolve():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] active_artifacts.valhalla_profile_cache drift: {artifacts['valhalla_profile_cache']!r} != {expected_prof_dir.as_posix()!r}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if not prof_manifest_p.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing profile_cache_manifest.json at {prof_manifest_p.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try: pm_doc = json.loads(prof_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid profile_cache_manifest.json {prof_manifest_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    if not isinstance(pm_doc, dict) or any(k not in pm_doc or str(pm_doc[k]) != v for k, v in pm_checks):
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] profile_cache_manifest.json drift at {prof_manifest_p.as_posix()} (expected profile={live_profile}, tiles_hash={live_tiles_hash})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    return manifest, cache_info


def _verify_toi_isochrone_coverage(config: Dict[str, Any], manifest: Dict[str, Any], cache_info: Dict[str, Any]) -> None:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-VAL-12] Verifies exact H3 Res 6 set coverage & O(1) ZSTD footers (or legacy pre-OM 83 monolith)."""
    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
    iso_dir, iso_path = Path(cache_info["isochrones_res9_dir"]), Path(cache_info["isochrones_res9_path"])
    pm_doc = json.loads(Path(cache_info["profile_manifest_path"]).read_text(encoding="utf-8"))
    pm_layout, man_layout = (str(pm_doc.get("cache_layout", "")).strip() if isinstance(pm_doc, dict) else ""), str(manifest.get("cache_layout", "")).strip()
    disk_parts = list_h3_res6_partitions(iso_dir)
    is_h3_layout = pm_layout in ("h3_res6_v1", "h3_res6_v2") or man_layout in ("h3_res6_v1", "h3_res6_v2") or bool(disk_parts)
    if is_h3_layout:
        active_key = f"global.toi_{active_toi}"
        if active_key not in config:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Unknown active_toi BBOX key '{active_key}' for H3 Res 6 preflight."
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)
        ab = compute_halo_bbox([float(x) for x in config[active_key]], float(config["global.halo_buffer_km"]))
        req_tiles = compute_toi_required_h3_res6(config, toi_slug=active_toi)
        pm_tables = pm_doc.get("tables") if isinstance(pm_doc, dict) else None
        iso_entry = pm_tables.get("valhalla_isochrones_res9") if isinstance(pm_tables, dict) else None
        tiles_meta = iso_entry.get("tiles") if isinstance(iso_entry, dict) else None
        remedy = f'make infra-activate stages="40-45" toi={active_toi} && make infra'
        if not iso_dir.is_dir():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing H3 Res 6 isochrones directory {iso_dir.as_posix()} for TOI '{active_toi}'; run '{remedy}'."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)
        missing_files: List[str] = []
        uncovered_tiles: List[str] = []
        for tile_hex in req_tiles:
            tile_p = disk_parts.get(tile_hex)
            if tile_p is None or not tile_p.is_file():
                missing_files.append(tile_hex)
                continue
            t_meta = tiles_meta.get(tile_hex) if isinstance(tiles_meta, dict) else None
            t_status = str(t_meta.get("status", "")).strip() if isinstance(t_meta, dict) else ""
            raw_ct = t_meta.get("covered_tois") if isinstance(t_meta, dict) else None
            t_cov = [str(t).strip() for t in (raw_ct if isinstance(raw_ct, list) else []) if isinstance(t, str) and t.strip()]
            t_covered = t_status == "complete" or (
                t_status == "partial" and (
                    active_toi in t_cov or any(
                        f"global.toi_{ct}" in config and len(ab) == 4 and len(config[f"global.toi_{ct}"]) == 4
                        and float(config[f"global.toi_{ct}"][0]) <= ab[0] and float(config[f"global.toi_{ct}"][1]) <= ab[1]
                        and float(config[f"global.toi_{ct}"][2]) >= ab[2] and float(config[f"global.toi_{ct}"][3]) >= ab[3]
                        for ct in t_cov
                    )
                )
            )
            if not t_covered:
                uncovered_tiles.append(tile_hex)
        if missing_files:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing {len(missing_files)}/{len(req_tiles)} H3 Res 6 isochrone partition(s) for TOI '{active_toi}' (sample={missing_files[:5]}); run '{remedy}'."
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        if uncovered_tiles:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Uncovered H3 Res 6 isochrone tile(s) for TOI '{active_toi}': {len(uncovered_tiles)}/{len(req_tiles)} (sample={uncovered_tiles[:5]}); run '{remedy}'."
            logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        total_rows = 0
        for tile_hex in req_tiles:
            tile_p = disk_parts[tile_hex]
            try: meta = pq.read_metadata(tile_p.as_posix())
            except (OSError, pa.ArrowInvalid) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Corrupted H3 Res 6 isochrone partition {tile_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
            nrows, t_m = int(meta.num_rows), (tiles_meta.get(tile_hex) if isinstance(tiles_meta, dict) else None)
            if nrows == 0 and int(meta.num_row_groups) == 0 and int(meta.num_columns) > 0 and isinstance(t_m, dict) and t_m.get("status") == "complete" and "rows" in t_m and int(t_m["rows"]) == 0: continue
            if nrows <= 0: tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Empty H3 Res 6 isochrone partition {tile_p.as_posix()} (0 rows)."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
            codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
            if codec != "ZSTD": tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-VAL-12] Non-ZSTD H3 Res 6 isochrone partition {tile_p.as_posix()} (compression={codec})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            total_rows += nrows
        if total_rows <= 0: tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Empty H3 Res 6 isochrones cache for TOI '{active_toi}' (total_rows=0)."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        return

    if not iso_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing offline isochrones Parquet at {iso_path.as_posix()}; run 'make infra'."
        logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try:
        meta = pq.read_metadata(iso_path.as_posix())
    except (OSError, pa.ArrowInvalid) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Corrupted offline isochrones Parquet {iso_path.as_posix()}: {exc}"
        logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
    if int(meta.num_rows) <= 0:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Empty offline isochrones Parquet {iso_path.as_posix()} (0 rows)."
        logger.error(tagged_msg); raise RuntimeError(tagged_msg)
    raw_cov = manifest["isochrones_coverage_tois"] if "isochrones_coverage_tois" in manifest else []
    covered_tois = [str(t).strip() for t in raw_cov if isinstance(t, str) and t.strip()] if isinstance(raw_cov, list) else []
    active_key = f"global.toi_{active_toi}"
    ab = [float(x) for x in config[active_key]] if active_key in config else []
    is_covered = active_toi in covered_tois or (
        len(ab) == 4 and any(
            f"global.toi_{ct}" in config and len(config[f"global.toi_{ct}"]) == 4
            and float(config[f"global.toi_{ct}"][0]) <= ab[0] and float(config[f"global.toi_{ct}"][1]) <= ab[1]
            and float(config[f"global.toi_{ct}"][2]) >= ab[2] and float(config[f"global.toi_{ct}"][3]) >= ab[3]
            for ct in covered_tois
        )
    )
    if not is_covered:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Active TOI '{active_toi}' not covered by isochrones_coverage_tois={covered_tois}."
        logger.error(tagged_msg); raise RuntimeError(tagged_msg)


def verify_infra_preflight(config: Dict[str, Any], active_stages: Sequence[str]) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] Orchestrates the Fail-Fast infra_v3 INFRA -> ISO pre-flight contract controls."""
    verify_toi_infra_coverage(config)
    manifest, cache_info = _load_and_verify_infra_manifest(config)
    verify_toi_infra_coverage(config, manifest=manifest, cache_info=cache_info)
    live_tiles_hash, live_bundle_hash, live_profile = str(cache_info["tiles_hash"]), str(cache_info["gtfs_bundle_hash"]), str(cache_info["profile_id"])
    active_set = set(active_stages)
    artifacts = manifest["active_artifacts"]
    transit_checked: List[str] = []
    if any(s in active_set and f"{s}.enabled" in config and bool(config[f"{s}.enabled"]) for s in ("enrich_gtfs_layer_res12", "ingest_overture_transit")):
        need_transit = [s for s in ("transit_stop", "transit_route") if bool(config[f"global.{s}"])]
        if need_transit:
            tb_dir = Path(str(artifacts["transit_baseline"]))
            tb_manifest_p = tb_dir / "transit_baseline_manifest.json"
            if not tb_manifest_p.is_file():
                logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit_baseline_manifest.json at {tb_manifest_p.as_posix()}.")
                raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit_baseline_manifest.json at {tb_manifest_p.as_posix()}.")
            try:
                tb_doc = json.loads(tb_manifest_p.read_text(encoding="utf-8"))
                tb_files: Dict[str, Any] = tb_doc["files"] if isinstance(tb_doc, dict) and isinstance(tb_doc.get("files"), dict) else {}
            except (OSError, ValueError) as exc:
                logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Invalid transit_baseline_manifest.json: {exc}")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Invalid transit_baseline_manifest.json: {exc}") from exc
            if isinstance(tb_doc, dict) and "gtfs_bundle_hash" in tb_doc and str(tb_doc["gtfs_bundle_hash"]) != live_bundle_hash:
                logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] transit_baseline_manifest gtfs_bundle_hash drift: {tb_doc['gtfs_bundle_hash']!r} != {live_bundle_hash!r}.")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] transit_baseline_manifest gtfs_bundle_hash drift: {tb_doc['gtfs_bundle_hash']!r} != {live_bundle_hash!r}.")
            for schema in need_transit:
                pq_path = tb_dir / f"{schema}_baseline.parquet"
                if not pq_path.is_file():
                    logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit baseline Parquet at {pq_path.as_posix()}.")
                    raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit baseline Parquet at {pq_path.as_posix()}.")
                try:
                    meta = pq.read_metadata(pq_path.as_posix())
                except (OSError, pa.ArrowInvalid) as exc:
                    logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Corrupted transit baseline Parquet {pq_path.as_posix()}: {exc}")
                    raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Corrupted transit baseline Parquet {pq_path.as_posix()}: {exc}") from exc
                if int(meta.num_rows) <= 0:
                    logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Empty transit baseline Parquet {pq_path.as_posix()} (0 rows).")
                    raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Empty transit baseline Parquet {pq_path.as_posix()} (0 rows).")
                codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
                if codec != "ZSTD":
                    logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-GTFS-01] Non-ZSTD transit baseline Parquet {pq_path.as_posix()} (compression={codec}).")
                    raise ValueError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-GTFS-01] Non-ZSTD transit baseline Parquet {pq_path.as_posix()} (compression={codec}).")
                if pq_path.name in tb_files:
                    entry = tb_files[pq_path.name]
                    if int(entry["rows"]) != int(meta.num_rows) or int(entry["size_bytes"]) != int(pq_path.stat().st_size):
                        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] Manifest mismatch on {pq_path.name} (rows/size_bytes drift).")
                        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] Manifest mismatch on {pq_path.name} (rows/size_bytes drift).")
                transit_checked.append(schema)
    pillars_res = verify_infra_v3_pillars_preflight(config, manifest, active_stages)
    v3_ok = bool(pillars_res["v3_pillars_verified"])
    need_iso = (
        ("route_valhalla_sparse_res11" in active_set and bool(config["route_valhalla_sparse_res11.use_isochrones_prefilter"]))
        or ("build_wide_feature_table_res12" in active_set and bool(config["build_wide_feature_table_res12.use_isochrones_res9_mask"]))
    )
    if need_iso and not v3_ok: _verify_toi_isochrone_coverage(config, manifest, cache_info)
    need_valhalla_http = False if v3_ok else bool(active_set & {"route_valhalla_sparse_res11", "probe_regional_macro_routes"})
    if need_valhalla_http:
        from tools.build_transit_baseline import TransitBaselineTool
        TransitBaselineTool.check_valhalla_multimodal_health(config, check_http=True)
    iso_checked = bool(need_iso or v3_ok)
    logger.info(f"[GLOBAL-ARC-14] [GLOBAL-ARC-52] INFRA->ISO pre-flight verified (tiles_hash={live_tiles_hash}, profile={live_profile}, bundle={live_bundle_hash}, transit={transit_checked}, iso={iso_checked}, valhalla_http={need_valhalla_http}, v3_pillars={v3_ok}).")
    result: Dict[str, Any] = {"graph_hash": live_tiles_hash, "tiles_hash": live_tiles_hash, "gtfs_bundle_hash": live_bundle_hash, "active_gtfs_profile": live_profile, "transit_checked": transit_checked, "isochrones_checked": iso_checked, "valhalla_http_checked": need_valhalla_http}
    if v3_ok: result.update({k: pillars_res[k] for k in ("v3_pillars_verified", "osm_graph_hash", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash")})
    return result
