# core/utils/execution/exec_valhalla_cache.py

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import time
from typing import Any, Dict, List, Optional, Tuple

from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock

logger = logging.getLogger(__name__)


def compute_valhalla_graph_fingerprint(config: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """[REG-VAL-11] & [GLOBAL-ARC-25] Computes deterministic infra_v2 graph hash from immutable inputs (path/mtime-free)."""
    schema_version = str(config["global.valhalla_cache_schema_version"]).strip().strip('"').strip("'")
    sample_bytes = int(config["global.valhalla_cache_fingerprint_sample_bytes"])
    hex_len = int(config["global.valhalla_cache_fingerprint_hex_len"])
    osm_release = str(config["global.osm_release"]).strip().strip('"').strip("'")
    osm_pbf_path = Path(str(config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
    gtfs_release = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
    ref_date = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
    ref_time = str(config["global.transit_reference_time"]).strip().strip('"').strip("'")
    prune_wkt = str(config["global.gtfs_prune_polygon_wkt"]).strip().strip('"').strip("'")
    min_stops = int(config["global.gtfs_min_stops_per_trip"])
    patch_start = str(config["global.gtfs_calendar_patch_start_date"]).strip().strip('"').strip("'")
    patch_end = str(config["global.gtfs_calendar_patch_end_date"]).strip().strip('"').strip("'")

    if osm_pbf_path.is_file():
        st = osm_pbf_path.stat()
        h_pbf = hashlib.sha256()
        with osm_pbf_path.open("rb") as f:
            head = f.read(sample_bytes)
            h_pbf.update(head)
            if st.st_size > sample_bytes:
                f.seek(max(0, st.st_size - sample_bytes))
                h_pbf.update(f.read(sample_bytes))
            else:
                h_pbf.update(head)
        osm_meta: Dict[str, Any] = {
            "release": osm_release,
            "size": int(st.st_size),
            "sample_sha256": h_pbf.hexdigest(),
        }
    else:
        osm_meta = {"release": osm_release, "status": "missing"}

    csv_keys = (
        ("gtfs_sources_cfg", "global.gtfs_sources_cfg_csv"),
        ("gtfs_route_types_cfg", "global.gtfs_route_types_cfg_csv"),
        ("valhalla_routing_profiles_cfg", "global.valhalla_routing_profiles_cfg_csv"),
    )
    csv_sha: Dict[str, str] = {}
    for label, cfg_key in csv_keys:
        csv_p = Path(str(config[cfg_key]).strip().strip('"').strip("'"))
        csv_sha[label] = hashlib.sha256(csv_p.read_bytes()).hexdigest() if csv_p.is_file() else "missing"

    mjolnir_cache = (
        int(config["infra_build_valhalla_graph.mjolnir_max_cache_size"])
        if "infra_build_valhalla_graph.mjolnir_max_cache_size" in config
        else 536870912
    )
    manifest: Dict[str, Any] = {
        "hash_algorithm_version": "infra_v2",
        "schema_version": schema_version,
        "osm_pbf": osm_meta,
        "gtfs_release": gtfs_release,
        "gtfs_params": {
            "transit_reference_date": ref_date,
            "transit_reference_time": ref_time,
            "gtfs_prune_polygon_sha256": hashlib.sha256(prune_wkt.encode("utf-8")).hexdigest(),
            "gtfs_min_stops_per_trip": min_stops,
            "calendar_patch_window": [patch_start, patch_end],
            "gtfs_sources_cfg_sha256": csv_sha["gtfs_sources_cfg"],
            "gtfs_route_types_cfg_sha256": csv_sha["gtfs_route_types_cfg"],
        },
        "valhalla_build_contract": {
            "valhalla_routing_profiles_cfg_sha256": csv_sha["valhalla_routing_profiles_cfg"],
            "valhalla_workarounds": ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"],
            "mjolnir_max_cache_size": mjolnir_cache,
        },
    }
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    fp = hashlib.sha256(payload).hexdigest()[:hex_len]
    return fp, manifest


def resolve_valhalla_cache_paths(config: Dict[str, Any]) -> Dict[str, Any]:
    """[REG-VAL-11] Resolves fingerprinted cache directory and Parquet file paths."""
    fp, manifest = compute_valhalla_graph_fingerprint(config)
    root_dir = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
    cache_dir = root_dir / fp
    return {
        "fingerprint": fp,
        "manifest": manifest,
        "cache_dir": cache_dir,
        "manifest_path": cache_dir / "cache_manifest.json",
        "edges_res11_path": cache_dir / "edges_res11_cache.parquet",
        "macro_edges_res9_path": cache_dir / "macro_edges_res9_cache.parquet",
        "transit_probes_res9_path": cache_dir / "transit_probes_res9_cache.parquet",
        "isochrones_res9_path": cache_dir / "valhalla_isochrones_res9.parquet",
    }


def write_valhalla_cache_manifest(
    cache_info: Dict[str, Any], table_stats: Optional[Dict[str, Any]] = None
) -> Path:
    """[REG-VAL-11] Atomically writes or merges cache_manifest.json via os.replace()."""
    cache_dir: Path = cache_info["cache_dir"]
    manifest_path: Path = cache_info["manifest_path"]
    cache_dir.mkdir(parents=True, exist_ok=True)
    with valhalla_cache_write_lock(cache_dir):
        merged_tables: Dict[str, Any] = {}
        legacy_fp: Optional[str] = None
        if manifest_path.is_file():
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    if isinstance(existing.get("tables"), dict):
                        merged_tables.update(existing["tables"])
                    if isinstance(existing.get("legacy_fingerprint"), str) and existing["legacy_fingerprint"]:
                        legacy_fp = existing["legacy_fingerprint"]
            except (OSError, ValueError) as err:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable existing manifest {manifest_path}: {err}")
        if table_stats:
            merged_tables.update(table_stats)
        doc: Dict[str, Any] = {
            "schema_version": "infra_v2",
            "graph_fingerprint": cache_info["fingerprint"],
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "fingerprint_inputs": cache_info["manifest"],
            "tables": merged_tables,
        }
        if legacy_fp is not None:
            doc["legacy_fingerprint"] = legacy_fp
        tmp_path = cache_dir / f".cache_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as e:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] Failed to write cache manifest {manifest_path}: {e}")
            raise RuntimeError(f"[REG-VAL-11] Failed to write cache manifest {manifest_path}: {e}") from e
    return manifest_path


def prune_valhalla_cache(config: Dict[str, Any], prune_all: bool = False) -> Dict[str, Any]:
    """[REG-VAL-11] Removes obsolete or TTL-expired fingerprinted cache dirs and orphan temp files."""
    info = resolve_valhalla_cache_paths(config)
    active_fp = str(info["fingerprint"])
    root_dir = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
    ttl_days = int(config["global.valhalla_cache_ttl_days"])
    ttl_sec = ttl_days * 86400.0
    now_ts = time.time()
    kept: List[str] = []
    removed: List[str] = []
    freed_bytes = 0
    if root_dir.exists():
        for entry in sorted(root_dir.iterdir()):
            if entry.is_dir():
                is_expired = False
                if ttl_days > 0:
                    manifest_p = entry / "cache_manifest.json"
                    ref_mtime = (
                        manifest_p.stat().st_mtime
                        if manifest_p.is_file()
                        else max((p.stat().st_mtime for p in entry.rglob("*") if p.is_file()), default=entry.stat().st_mtime)
                    )
                    is_expired = (now_ts - ref_mtime) > ttl_sec
                if prune_all or is_expired or entry.name != active_fp:
                    freed_bytes += sum(p.stat().st_size for p in entry.rglob("*") if p.is_file())
                    shutil.rmtree(entry)
                    removed.append(entry.name)
                else:
                    kept.append(entry.name)
                    for tf in list(entry.glob("*.tmp.*")):
                        if tf.is_file():
                            freed_bytes += tf.stat().st_size
                            tf.unlink(missing_ok=True)
                            removed.append(f"{entry.name}/{tf.name}")
            elif entry.is_file() and ".tmp." in entry.name:
                freed_bytes += entry.stat().st_size
                entry.unlink(missing_ok=True)
                removed.append(entry.name)
    return {
        "active_fingerprint": active_fp,
        "kept": sorted(kept),
        "removed": sorted(removed),
        "freed_mb": round(freed_bytes / (1024.0 * 1024.0), 3),
    }
