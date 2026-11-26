# core/utils/execution/exec_valhalla_cache.py

import csv
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import time
from typing import Any, Dict, List, Optional, Tuple

from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_manifest_refs import resolve_protected_valhalla_tiles_hashes

logger = logging.getLogger(__name__)
_PROFILE_SCOPED_TABLES = frozenset({"transit_probes_res9_cache", "valhalla_isochrones_res9"})
_OSM_SOURCES_COLS = ("osm_source_id", "osm_bundle_id", "country_iso2", "pbf_filename", "geofabrik_region", "merge_order", "enabled")


def compute_valhalla_graph_fingerprint(config: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """[REG-VAL-11] & [GLOBAL-ARC-25] Computes deterministic infra_v3 tiles_hash (mono-PBF parity & multi-PBF bundles)."""
    schema_version = str(config["global.valhalla_cache_schema_version"]).strip().strip('"').strip("'")
    sample_bytes = int(config["global.valhalla_cache_fingerprint_sample_bytes"])
    hex_len = int(config["global.valhalla_cache_fingerprint_hex_len"])
    osm_release = str(config["global.osm_release"]).strip().strip('"').strip("'")
    osm_pbf_path = Path(str(config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
    gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(config)
    active_bundle = str(config["global.active_osm_bundle"]).strip().strip('"').strip("'") if "global.active_osm_bundle" in config else "be_national"
    osm_cfg_raw = str(config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'") if "global.osm_sources_cfg_csv" in config else ""
    bundle_rows: List[Dict[str, str]] = []
    if osm_cfg_raw:
        osm_cfg_p = Path(osm_cfg_raw)
        if not osm_cfg_p.is_file():
            raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-25] Missing osm_sources_cfg CSV: {osm_cfg_p}")
        osm_reader = csv.DictReader([ln for ln in osm_cfg_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
        if osm_reader.fieldnames is None or not set(_OSM_SOURCES_COLS).issubset(set(osm_reader.fieldnames)):
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Invalid columns in {osm_cfg_p}: expected {_OSM_SOURCES_COLS}")
        for r_osm in osm_reader:
            for col in _OSM_SOURCES_COLS:
                if r_osm[col] is None or not r_osm[col].strip():
                    raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Empty value in column '{col}' of {osm_cfg_p}")
            if r_osm["osm_bundle_id"].strip() == active_bundle and r_osm["enabled"].strip().lower() == "true":
                _ = (r_osm["geofabrik_region"].strip(), int(r_osm["merge_order"].strip()))
                bundle_rows.append(r_osm)
        if not bundle_rows:
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Unknown or empty active_osm_bundle '{active_bundle}' in {osm_cfg_p}")
        bundle_rows.sort(key=lambda r: (int(r["merge_order"].strip()), r["osm_source_id"].strip()))

    osm_field_key = "osm_pbf"
    osm_field_val: Any = None
    if len(bundle_rows) <= 1:
        if osm_pbf_path.is_file():
            st, h_pbf = osm_pbf_path.stat(), hashlib.sha256()
            with osm_pbf_path.open("rb") as f:
                head = f.read(sample_bytes)
                h_pbf.update(head)
                f.seek(max(0, st.st_size - sample_bytes)) if st.st_size > sample_bytes else None
                h_pbf.update(f.read(sample_bytes) if st.st_size > sample_bytes else head)
            osm_field_val = {"release": osm_release, "size": int(st.st_size), "sample_sha256": h_pbf.hexdigest()}
        else:
            osm_field_val = {"release": osm_release, "status": "missing"}
    else:
        osm_field_key = "osm_pbfs"
        pbfs_meta: List[Dict[str, Any]] = []
        for br in bundle_rows:
            pbf_fn = br["pbf_filename"].strip()
            src_pbf = osm_pbf_path.parent / pbf_fn
            entry: Dict[str, Any] = {
                "osm_source_id": br["osm_source_id"].strip(), "country_iso2": br["country_iso2"].strip(),
                "pbf_filename": pbf_fn, "merge_order": int(br["merge_order"].strip()), "release": osm_release,
            }
            if src_pbf.is_file():
                st, h_pbf = src_pbf.stat(), hashlib.sha256()
                with src_pbf.open("rb") as f:
                    head = f.read(sample_bytes)
                    h_pbf.update(head)
                    f.seek(max(0, st.st_size - sample_bytes)) if st.st_size > sample_bytes else None
                    h_pbf.update(f.read(sample_bytes) if st.st_size > sample_bytes else head)
                entry["size"], entry["sample_sha256"] = int(st.st_size), h_pbf.hexdigest()
            else:
                entry["status"] = "missing"
            pbfs_meta.append(entry)
        osm_field_val = pbfs_meta

    val_prof_p = Path(str(config["global.valhalla_routing_profiles_cfg_csv"]).strip().strip('"').strip("'"))
    val_prof_sha = hashlib.sha256(val_prof_p.read_bytes()).hexdigest() if val_prof_p.is_file() else "missing"
    mjolnir_cache = int(config["infra_build_valhalla_graph.mjolnir_max_cache_size"]) if "infra_build_valhalla_graph.mjolnir_max_cache_size" in config else 536870912
    manifest: Dict[str, Any] = {
        "hash_algorithm_version": "infra_v3",
        "schema_version": schema_version,
        osm_field_key: osm_field_val,
        "gtfs_bundle_hash": gtfs_bundle_hash,
        "valhalla_build_contract": {
            "valhalla_routing_profiles_cfg_sha256": val_prof_sha,
            "valhalla_workarounds": ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"],
            "mjolnir_max_cache_size": mjolnir_cache,
        },
    }
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    tiles_hash = hashlib.sha256(payload).hexdigest()[:hex_len]
    return tiles_hash, manifest


def resolve_valhalla_cache_paths(config: Dict[str, Any]) -> Dict[str, Any]:
    """[REG-VAL-11] Resolves tiles_hash cache directory and profile_id-isolated temporal paths."""
    active_profile = resolve_active_gtfs_profile(config)
    profile_id = str(active_profile["profile_id"])
    tiles_hash, manifest = compute_valhalla_graph_fingerprint(config)
    root_dir = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
    cache_dir = root_dir / tiles_hash
    profile_cache_dir = cache_dir / "profiles" / profile_id
    edges_r11 = cache_dir / "edges_res11_cache.parquet"
    macro_r9 = cache_dir / "macro_edges_res9_cache.parquet"
    return {
        "tiles_hash": tiles_hash,
        "graph_hash": tiles_hash,
        "fingerprint": tiles_hash,
        "gtfs_bundle_hash": str(manifest["gtfs_bundle_hash"]),
        "profile_id": profile_id,
        "transit_reference_date": str(active_profile["transit_reference_date"]),
        "transit_reference_time": str(active_profile["transit_reference_time"]),
        "manifest": manifest,
        "cache_dir": cache_dir,
        "profile_cache_dir": profile_cache_dir,
        "manifest_path": cache_dir / "cache_manifest.json",
        "profile_manifest_path": profile_cache_dir / "profile_cache_manifest.json",
        "edges_res11_path": edges_r11,
        "edges_res11_cache_path": edges_r11,
        "macro_edges_res9_path": macro_r9,
        "macro_edges_res9_cache_path": macro_r9,
        "transit_probes_res9_path": profile_cache_dir / "transit_probes_res9_cache.parquet",
        "isochrones_res9_path": profile_cache_dir / "valhalla_isochrones_res9.parquet",
        "cache_layout": "h3_res6_v1",
        "edges_res11_dir": cache_dir / "edges_res11_cache",
        "macro_edges_res9_dir": cache_dir / "macro_edges_res9_cache",
        "transit_probes_res9_dir": profile_cache_dir / "transit_probes_res9_cache",
        "isochrones_res9_dir": profile_cache_dir / "valhalla_isochrones_res9",
    }


def write_valhalla_cache_manifest(
    cache_info: Dict[str, Any], table_stats: Optional[Dict[str, Any]] = None
) -> Path:
    """[REG-VAL-11] Atomically writes cache_manifest.json and profile_cache_manifest.json via os.replace()."""
    cache_dir: Path = cache_info["cache_dir"]
    manifest_path: Path = cache_info["manifest_path"]
    tiles_hash = str(cache_info["tiles_hash"] if "tiles_hash" in cache_info else cache_info["fingerprint"])
    gtfs_bundle_hash = str(
        cache_info["gtfs_bundle_hash"]
        if "gtfs_bundle_hash" in cache_info
        else cache_info["manifest"].get("gtfs_bundle_hash", "")
    )
    profile_id = str(cache_info["profile_id"]) if "profile_id" in cache_info else None
    profile_cache_dir: Optional[Path] = (
        cache_info["profile_cache_dir"]
        if "profile_cache_dir" in cache_info
        else (cache_dir / "profiles" / profile_id if profile_id else None)
    )
    profile_manifest_path: Optional[Path] = (
        cache_info["profile_manifest_path"]
        if "profile_manifest_path" in cache_info
        else (profile_cache_dir / "profile_cache_manifest.json" if profile_cache_dir else None)
    )
    non_transit_stats = {k: v for k, v in (table_stats or {}).items() if k not in _PROFILE_SCOPED_TABLES}
    profile_stats = {k: v for k, v in (table_stats or {}).items() if k in _PROFILE_SCOPED_TABLES}
    cache_layout = str(cache_info["cache_layout"]) if "cache_layout" in cache_info else "h3_res6_v1"
    cache_dir.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    with valhalla_cache_write_lock(cache_dir):
        merged_tables: Dict[str, Any] = {}
        merged_profiles: Dict[str, Any] = {}
        legacy_fp: Optional[str] = None
        if manifest_path.is_file():
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    if isinstance(existing.get("tables"), dict):
                        merged_tables.update(existing["tables"])
                    if isinstance(existing.get("profiles"), dict):
                        merged_profiles.update(existing["profiles"])
                    if isinstance(existing.get("legacy_fingerprint"), str) and existing["legacy_fingerprint"]:
                        legacy_fp = existing["legacy_fingerprint"]
            except (OSError, ValueError) as err:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable existing manifest {manifest_path}: {err}")
        if non_transit_stats:
            merged_tables.update(non_transit_stats)
        if profile_stats and profile_id and profile_cache_dir is not None and profile_manifest_path is not None:
            profile_cache_dir.mkdir(parents=True, exist_ok=True)
            merged_prof_tables: Dict[str, Any] = {}
            if profile_manifest_path.is_file():
                try:
                    prev_p = json.loads(profile_manifest_path.read_text(encoding="utf-8"))
                    if isinstance(prev_p, dict) and isinstance(prev_p.get("tables"), dict):
                        merged_prof_tables.update(prev_p["tables"])
                except (OSError, ValueError) as err:
                    logger.warning(f"[REG-VAL-11] Ignoring unreadable profile manifest {profile_manifest_path}: {err}")
            merged_prof_tables.update(profile_stats)
            prof_doc: Dict[str, Any] = {
                "schema_version": "infra_v3",
                "cache_layout": cache_layout,
                "profile_id": profile_id,
                "tiles_hash": tiles_hash,
                "graph_hash": tiles_hash,
                "gtfs_bundle_hash": gtfs_bundle_hash,
                "transit_reference_date": str(cache_info["transit_reference_date"]) if "transit_reference_date" in cache_info else "",
                "transit_reference_time": str(cache_info["transit_reference_time"]) if "transit_reference_time" in cache_info else "",
                "updated_at_utc": now_iso,
                "tables": merged_prof_tables,
            }
            tmp_prof = profile_cache_dir / f".profile_cache_manifest.json.tmp.{os.getpid()}"
            try:
                tmp_prof.write_text(json.dumps(prof_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                os.replace(tmp_prof, profile_manifest_path)
            except Exception as exc:
                tmp_prof.unlink(missing_ok=True)
                logger.error(f"[REG-VAL-11] Failed to write profile manifest {profile_manifest_path}: {exc}")
                raise RuntimeError(f"[REG-VAL-11] Failed to write profile manifest {profile_manifest_path}: {exc}") from exc
            merged_profiles[profile_id] = {
                "profile_manifest": f"profiles/{profile_id}/profile_cache_manifest.json",
                "updated_at_utc": now_iso,
            }
        doc: Dict[str, Any] = {
            "schema_version": "infra_v3",
            "cache_layout": cache_layout,
            "tiles_hash": tiles_hash,
            "graph_fingerprint": tiles_hash,
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "updated_at_utc": now_iso,
            "fingerprint_inputs": cache_info["manifest"],
            "tables": merged_tables,
            "profiles": merged_profiles,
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
    active_fp = str(info["tiles_hash"])
    protected_fps = resolve_protected_valhalla_tiles_hashes(config, active_fp, compute_valhalla_graph_fingerprint)
    root_dir = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
    ttl_days = int(config["global.valhalla_cache_ttl_days"])
    ttl_sec, now_ts = ttl_days * 86400.0, time.time()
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
                        manifest_p.stat().st_mtime if manifest_p.is_file()
                        else max((p.stat().st_mtime for p in entry.rglob("*") if p.is_file()), default=entry.stat().st_mtime)
                    )
                    is_expired = (now_ts - ref_mtime) > ttl_sec
                if prune_all or is_expired or entry.name not in protected_fps:
                    freed_bytes += sum(p.stat().st_size for p in entry.rglob("*") if p.is_file())
                    shutil.rmtree(entry)
                    removed.append(entry.name)
                else:
                    kept.append(entry.name)
                    for tf in list(entry.rglob("*.tmp.*")):
                        if tf.is_file():
                            freed_bytes += tf.stat().st_size
                            tf.unlink(missing_ok=True)
                            removed.append(f"{entry.name}/{tf.relative_to(entry).as_posix()}")
            elif entry.is_file() and ".tmp." in entry.name:
                freed_bytes += entry.stat().st_size
                entry.unlink(missing_ok=True)
                removed.append(entry.name)
    return {
        "active_fingerprint": active_fp,
        "protected_fingerprints": sorted(protected_fps),
        "kept": sorted(kept),
        "removed": sorted(removed),
        "freed_mb": round(freed_bytes / (1024.0 * 1024.0), 3),
    }
