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
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint, resolve_valhalla_cache_paths

logger = logging.getLogger(__name__)
_REQUIRED_MANIFEST_KEYS = (
    "schema_version", "graph_hash", "osm_release", "gtfs_release",
    "transit_reference_date", "transit_reference_time", "active_artifacts",
)


@contextmanager
def infra_read_lock(config: Dict[str, Any], timeout_sec: float = 0.0) -> Iterator[Path]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] Acquires shared LOCK_SH preventing concurrent Valhalla tile swap."""
    with infra_swap_lock(resolve_infra_swap_lock_path(config), exclusive=False, timeout_sec=timeout_sec) as lp:
        yield lp


def _load_and_verify_infra_manifest(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-25] [REG-VAL-10] [REG-VAL-11] Verifies infra_v2 manifest, graph_hash & active symlink."""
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
    if manifest["schema_version"] != "infra_v2" or not isinstance(manifest["active_artifacts"], dict):
        logger.error(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Unsupported INFRA manifest schema_version={manifest['schema_version']!r}.")
        raise ValueError(f"[GLOBAL-ARC-14] [GLOBAL-ARC-25] Unsupported INFRA manifest schema_version={manifest['schema_version']!r}.")
    live_hash, _ = compute_valhalla_graph_fingerprint(config)
    if str(manifest["graph_hash"]) != live_hash:
        logger.error(f"[REG-VAL-10] [REG-VAL-11] Graph hash drift: manifest={manifest['graph_hash']} != live={live_hash}.")
        raise ValueError(f"[REG-VAL-10] [REG-VAL-11] Graph hash drift: manifest={manifest['graph_hash']} != live={live_hash}.")
    for field in ("osm_release", "gtfs_release", "transit_reference_date", "transit_reference_time"):
        expected = str(config[f"global.{field}"]).strip().strip('"').strip("'")
        if str(manifest[field]) != expected:
            logger.error(f"[REG-VAL-10] [REG-VAL-11] INFRA manifest drift on '{field}': {manifest[field]!r} != {expected!r}.")
            raise ValueError(f"[REG-VAL-10] [REG-VAL-11] INFRA manifest drift on '{field}': {manifest[field]!r} != {expected!r}.")
    tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
    active_link = tiles_base / "active"
    if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != live_hash:
        logger.error(f"[REG-VAL-10] [REG-VAL-11] Valhalla active symlink desynchronized at {active_link.as_posix()} (expected -> {live_hash}).")
        raise ValueError(f"[REG-VAL-10] [REG-VAL-11] Valhalla active symlink desynchronized at {active_link.as_posix()} (expected -> {live_hash}).")
    tiles_manifest_p = tiles_base / live_hash / "valhalla_tiles_manifest.json"
    if not tiles_manifest_p.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Missing valhalla_tiles_manifest.json at {tiles_manifest_p.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Missing valhalla_tiles_manifest.json at {tiles_manifest_p.as_posix()}.")
    try:
        tm_doc = json.loads(tiles_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Invalid valhalla_tiles_manifest.json {tiles_manifest_p.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] Invalid valhalla_tiles_manifest.json {tiles_manifest_p.as_posix()}: {exc}") from exc
    if not isinstance(tm_doc, dict) or "graph_hash" not in tm_doc or str(tm_doc["graph_hash"]) != live_hash:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] valhalla_tiles_manifest graph_hash drift at {tiles_manifest_p.as_posix()} (expected {live_hash}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-10] [REG-VAL-11] valhalla_tiles_manifest graph_hash drift at {tiles_manifest_p.as_posix()} (expected {live_hash}).")
    artifacts = manifest["active_artifacts"]
    cache_dir = (
        Path(str(artifacts["valhalla_cache"]))
        if "valhalla_cache" in artifacts
        else Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'")) / live_hash
    )
    cache_manifest_p = cache_dir / "cache_manifest.json"
    if not cache_manifest_p.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing cache_manifest.json at {cache_manifest_p.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-VAL-11] Missing cache_manifest.json at {cache_manifest_p.as_posix()}.")
    try:
        cm_doc = json.loads(cache_manifest_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid cache_manifest.json {cache_manifest_p.as_posix()}: {exc}")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid cache_manifest.json {cache_manifest_p.as_posix()}: {exc}") from exc
    if not isinstance(cm_doc, dict) or "graph_fingerprint" not in cm_doc or str(cm_doc["graph_fingerprint"]) != live_hash:
        logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] cache_manifest graph_fingerprint drift at {cache_manifest_p.as_posix()} (expected {live_hash}).")
        raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] cache_manifest graph_fingerprint drift at {cache_manifest_p.as_posix()} (expected {live_hash}).")
    return manifest, live_hash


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
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] Orchestrates the 5 Fail-Fast INFRA -> ISO pre-flight contract controls."""
    manifest, live_hash = _load_and_verify_infra_manifest(config)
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
                codec = (
                    str(meta.row_group(0).column(0).compression).upper()
                    if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0
                    else "UNKNOWN"
                )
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
        _verify_toi_isochrone_coverage(config, manifest, resolve_valhalla_cache_paths(config)["isochrones_res9_path"])
    need_valhalla_http = bool(active_set & {"route_valhalla_sparse_res11", "probe_regional_macro_routes"})
    if need_valhalla_http:
        from tools.build_transit_baseline import TransitBaselineTool
        TransitBaselineTool.check_valhalla_multimodal_health(config, check_http=True)
    logger.info(f"[GLOBAL-ARC-14] [GLOBAL-ARC-52] INFRA->ISO pre-flight verified (graph_hash={live_hash}, transit={transit_checked}, iso={need_iso}, valhalla_http={need_valhalla_http}).")
    return {"graph_hash": live_hash, "transit_checked": transit_checked, "isochrones_checked": need_iso, "valhalla_http_checked": need_valhalla_http}
