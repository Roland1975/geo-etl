# core/utils/dag/infra_preflight_guard.py

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths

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
    """[GLOBAL-ARC-14] [GLOBAL-ARC-25] [REG-VAL-10] [REG-VAL-11] Verifies infra_v3 manifest, hashes, symlink & profile cache."""
    manifest_path = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
    if not manifest_path.is_file():
        logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Missing INFRA manifest at {manifest_path.as_posix()}; run 'make infra'.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Missing INFRA manifest at {manifest_path.as_posix()}; run 'make infra'.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Invalid JSON in INFRA manifest {manifest_path.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Invalid JSON in INFRA manifest {manifest_path.as_posix()}: {exc}") from exc
    if not isinstance(manifest, dict) or any(k not in manifest for k in _REQUIRED_MANIFEST_KEYS):
        logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Malformed INFRA manifest {manifest_path.as_posix()}: missing required keys.")
        raise ValueError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Malformed INFRA manifest {manifest_path.as_posix()}: missing required keys.")
    if manifest["schema_version"] != "infra_v3" or not isinstance(manifest["active_artifacts"], dict):
        logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Unsupported INFRA manifest schema_version={manifest['schema_version']!r}.")
        raise ValueError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Unsupported INFRA manifest schema_version={manifest['schema_version']!r}.")

    cache_info = resolve_valhalla_cache_paths(config)
    live_tiles_hash, live_bundle_hash = str(cache_info["tiles_hash"]), str(cache_info["gtfs_bundle_hash"])
    live_profile = str(cache_info["profile_id"])
    live_ref_date, live_ref_time = str(cache_info["transit_reference_date"]), str(cache_info["transit_reference_time"])
    live_osm_rel = str(config["global.osm_release"]).strip().strip('"').strip("'")
    if str(manifest["tiles_hash"]) != live_tiles_hash or str(manifest["graph_hash"]) != live_tiles_hash:
        logger.error(f"[REG-VAL-10] [REG-VAL-11] Graph hash drift: manifest=({manifest['tiles_hash']}/{manifest['graph_hash']}) != live={live_tiles_hash}.")
        raise ValueError(f"[REG-VAL-10] [REG-VAL-11] Graph hash drift: manifest=({manifest['tiles_hash']}/{manifest['graph_hash']}) != live={live_tiles_hash}.")
    if str(manifest["active_gtfs_profile"]) != live_profile:
        logger.error(f"[GLOBAL-ARC-14] [REG-GEN-DAT-01] [REG-VAL-11] Active GTFS profile drift: manifest={manifest['active_gtfs_profile']!r} != live={live_profile!r}.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GEN-DAT-01] [REG-VAL-11] Active GTFS profile drift: manifest={manifest['active_gtfs_profile']!r} != live={live_profile!r}.")
    if str(manifest["gtfs_bundle_hash"]) != live_bundle_hash:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] GTFS bundle hash drift: manifest={manifest['gtfs_bundle_hash']!r} != live={live_bundle_hash!r}.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] GTFS bundle hash drift: manifest={manifest['gtfs_bundle_hash']!r} != live={live_bundle_hash!r}.")
    for field, expected in (("osm_release", live_osm_rel), ("transit_reference_date", live_ref_date), ("transit_reference_time", live_ref_time)):
        if str(manifest[field]) != expected:
            logger.error(f"[REG-VAL-10] [REG-VAL-11] INFRA manifest drift on '{field}': {manifest[field]!r} != {expected!r}.")
            raise ValueError(f"[REG-VAL-10] [REG-VAL-11] INFRA manifest drift on '{field}': {manifest[field]!r} != {expected!r}.")

    tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
    active_link = tiles_base / "active"
    if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != live_tiles_hash:
        logger.error(f"[REG-VAL-10] [REG-VAL-11] Valhalla active symlink desynchronized at {active_link.as_posix()} (expected -> {live_tiles_hash}).")
        raise ValueError(f"[REG-VAL-10] [REG-VAL-11] Valhalla active symlink desynchronized at {active_link.as_posix()} (expected -> {live_tiles_hash}).")
    tiles_manifest_p = tiles_base / live_tiles_hash / "valhalla_tiles_manifest.json"
    if not tiles_manifest_p.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Missing valhalla_tiles_manifest.json at {tiles_manifest_p.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Missing valhalla_tiles_manifest.json at {tiles_manifest_p.as_posix()}.")
    try:
        tm_doc = json.loads(tiles_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Invalid valhalla_tiles_manifest.json {tiles_manifest_p.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Invalid valhalla_tiles_manifest.json {tiles_manifest_p.as_posix()}: {exc}") from exc
    tm_hash = str(tm_doc["tiles_hash"]) if isinstance(tm_doc, dict) and "tiles_hash" in tm_doc else (str(tm_doc["graph_hash"]) if isinstance(tm_doc, dict) and "graph_hash" in tm_doc else "")
    if not isinstance(tm_doc, dict) or tm_hash != live_tiles_hash or ("graph_hash" in tm_doc and str(tm_doc["graph_hash"]) != live_tiles_hash):
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] valhalla_tiles_manifest tiles/graph_hash drift at {tiles_manifest_p.as_posix()} (expected {live_tiles_hash}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] valhalla_tiles_manifest tiles/graph_hash drift at {tiles_manifest_p.as_posix()} (expected {live_tiles_hash}).")
    if "gtfs_bundle_hash" in tm_doc and str(tm_doc["gtfs_bundle_hash"]) != live_bundle_hash:
        logger.error(f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] valhalla_tiles_manifest gtfs_bundle_hash drift at {tiles_manifest_p.as_posix()}.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-GTFS-01] [REG-VAL-11] valhalla_tiles_manifest gtfs_bundle_hash drift at {tiles_manifest_p.as_posix()}.")

    artifacts = manifest["active_artifacts"]
    cache_dir = Path(str(artifacts["valhalla_cache"])) if "valhalla_cache" in artifacts else cache_info["cache_dir"]
    cache_manifest_p = cache_dir / "cache_manifest.json"
    if not cache_manifest_p.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing cache_manifest.json at {cache_manifest_p.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing cache_manifest.json at {cache_manifest_p.as_posix()}.")
    try:
        cm_doc = json.loads(cache_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid cache_manifest.json {cache_manifest_p.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid cache_manifest.json {cache_manifest_p.as_posix()}: {exc}") from exc
    if not isinstance(cm_doc, dict) or "graph_fingerprint" not in cm_doc or str(cm_doc["graph_fingerprint"]) != live_tiles_hash or ("tiles_hash" in cm_doc and str(cm_doc["tiles_hash"]) != live_tiles_hash) or ("gtfs_bundle_hash" in cm_doc and str(cm_doc["gtfs_bundle_hash"]) != live_bundle_hash):
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] cache_manifest drift at {cache_manifest_p.as_posix()} (expected tiles_hash={live_tiles_hash}, gtfs_bundle_hash={live_bundle_hash}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] cache_manifest drift at {cache_manifest_p.as_posix()} (expected tiles_hash={live_tiles_hash}, gtfs_bundle_hash={live_bundle_hash}).")

    expected_prof_dir: Path = cache_info["profile_cache_dir"]
    if "valhalla_profile_cache" in artifacts and Path(str(artifacts["valhalla_profile_cache"])).resolve() != expected_prof_dir.resolve():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] active_artifacts.valhalla_profile_cache drift: {artifacts['valhalla_profile_cache']!r} != {expected_prof_dir.as_posix()!r}.")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] active_artifacts.valhalla_profile_cache drift: {artifacts['valhalla_profile_cache']!r} != {expected_prof_dir.as_posix()!r}.")
    prof_manifest_p: Path = cache_info["profile_manifest_path"]
    if not prof_manifest_p.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing profile_cache_manifest.json at {prof_manifest_p.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing profile_cache_manifest.json at {prof_manifest_p.as_posix()}.")
    try:
        pm_doc = json.loads(prof_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid profile_cache_manifest.json {prof_manifest_p.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid profile_cache_manifest.json {prof_manifest_p.as_posix()}: {exc}") from exc
    expected_pm = (
        ("schema_version", "infra_v3"), ("profile_id", live_profile), ("tiles_hash", live_tiles_hash),
        ("gtfs_bundle_hash", live_bundle_hash), ("transit_reference_date", live_ref_date), ("transit_reference_time", live_ref_time),
    )
    if not isinstance(pm_doc, dict) or any(k not in pm_doc or str(pm_doc[k]) != v for k, v in expected_pm):
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] profile_cache_manifest.json drift at {prof_manifest_p.as_posix()} (expected profile={live_profile}, tiles_hash={live_tiles_hash}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] profile_cache_manifest.json drift at {prof_manifest_p.as_posix()} (expected profile={live_profile}, tiles_hash={live_tiles_hash}).")
    return manifest, cache_info


def _verify_toi_isochrone_coverage(config: Dict[str, Any], manifest: Dict[str, Any], iso_path: Path) -> None:
    """[GLOBAL-ARC-14] [REG-VAL-12] Verifies O(1) Parquet footer & active TOI BBOX coverage of offline isochrones."""
    if not iso_path.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-12] Missing offline isochrones Parquet at {iso_path.as_posix()}; run 'make infra'.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-12] Missing offline isochrones Parquet at {iso_path.as_posix()}; run 'make infra'.")
    try:
        meta = pq.read_metadata(iso_path.as_posix())
    except (OSError, pa.ArrowInvalid) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-12] Corrupted offline isochrones Parquet {iso_path.as_posix()}: {exc}")
        raise RuntimeError(f"[GLOBAL-ARC-14] [REG-VAL-12] Corrupted offline isochrones Parquet {iso_path.as_posix()}: {exc}") from exc
    if int(meta.num_rows) <= 0:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-12] Empty offline isochrones Parquet {iso_path.as_posix()} (0 rows).")
        raise RuntimeError(f"[GLOBAL-ARC-14] [REG-VAL-12] Empty offline isochrones Parquet {iso_path.as_posix()} (0 rows).")
    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
    raw_cov = manifest["isochrones_coverage_tois"] if "isochrones_coverage_tois" in manifest else []
    covered_tois = [str(t).strip() for t in raw_cov if isinstance(t, str) and t.strip()] if isinstance(raw_cov, list) else []
    is_covered = active_toi in covered_tois
    active_key = f"global.toi_{active_toi}"
    if not is_covered and active_key in config:
        ab = [float(x) for x in config[active_key]]
        for cov_toi in covered_tois:
            cov_key = f"global.toi_{cov_toi}"
            if cov_key in config:
                cb = [float(x) for x in config[cov_key]]
                if len(ab) == 4 and len(cb) == 4 and cb[0] <= ab[0] and cb[1] <= ab[1] and cb[2] >= ab[2] and cb[3] >= ab[3]:
                    is_covered = True
                    break
    if not is_covered:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-12] Active TOI '{active_toi}' not covered by isochrones_coverage_tois={covered_tois}.")
        raise RuntimeError(f"[GLOBAL-ARC-14] [REG-VAL-12] Active TOI '{active_toi}' not covered by isochrones_coverage_tois={covered_tois}.")


def verify_infra_preflight(config: Dict[str, Any], active_stages: Sequence[str]) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] Orchestrates the Fail-Fast infra_v3 INFRA -> ISO pre-flight contract controls."""
    manifest, cache_info = _load_and_verify_infra_manifest(config)
    live_tiles_hash, live_bundle_hash, live_profile = str(cache_info["tiles_hash"]), str(cache_info["gtfs_bundle_hash"]), str(cache_info["profile_id"])
    active_set = set(active_stages)
    artifacts = manifest["active_artifacts"]
    transit_checked: List[str] = []
    if "ingest_overture_transit" in active_set and bool(config["ingest_overture_transit.enabled"]):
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
    need_iso = (
        ("route_valhalla_sparse_res11" in active_set and bool(config["route_valhalla_sparse_res11.use_isochrones_prefilter"]))
        or ("build_wide_feature_table_res12" in active_set and bool(config["build_wide_feature_table_res12.use_isochrones_res9_mask"]))
    )
    if need_iso:
        _verify_toi_isochrone_coverage(config, manifest, cache_info["isochrones_res9_path"])
    need_valhalla_http = bool(active_set & {"route_valhalla_sparse_res11", "probe_regional_macro_routes"})
    if need_valhalla_http:
        from tools.build_transit_baseline import TransitBaselineTool
        TransitBaselineTool.check_valhalla_multimodal_health(config, check_http=True)
    logger.info(f"[GLOBAL-ARC-14] [GLOBAL-ARC-52] INFRA->ISO pre-flight verified (tiles_hash={live_tiles_hash}, profile={live_profile}, bundle={live_bundle_hash}, transit={transit_checked}, iso={need_iso}, valhalla_http={need_valhalla_http}).")
    return {
        "graph_hash": live_tiles_hash, "tiles_hash": live_tiles_hash, "gtfs_bundle_hash": live_bundle_hash,
        "active_gtfs_profile": live_profile, "transit_checked": transit_checked,
        "isochrones_checked": need_iso, "valhalla_http_checked": need_valhalla_http,
    }
