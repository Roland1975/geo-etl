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

logger = logging.getLogger(__name__)


def compute_valhalla_graph_fingerprint(config: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """[REG-VAL-11] & [GLOBAL-ARC-25] Computes deterministic graph fingerprint and manifest metadata."""
    tiles_path = Path(str(config["global.valhalla_tiles_tar_path"]).strip().strip('"').strip("'"))
    baseline_dir = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
    ref_date = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
    ref_time = str(config["global.transit_reference_time"]).strip().strip('"').strip("'")
    sample_bytes = int(config["global.valhalla_cache_fingerprint_sample_bytes"])
    schema_version = str(config["global.valhalla_cache_schema_version"]).strip().strip('"').strip("'")
    hex_len = int(config["global.valhalla_cache_fingerprint_hex_len"])

    v_json = tiles_path.parent / "valhalla.json"
    v_json_sha = hashlib.sha256(v_json.read_bytes()).hexdigest() if v_json.is_file() else "missing"
    if tiles_path.is_file():
        st = tiles_path.stat()
        h_tiles = hashlib.sha256()
        with tiles_path.open("rb") as f:
            head = f.read(sample_bytes)
            h_tiles.update(head)
            if st.st_size > sample_bytes:
                f.seek(max(0, st.st_size - sample_bytes))
                h_tiles.update(f.read(sample_bytes))
            else:
                h_tiles.update(head)
        tiles_meta: Dict[str, Any] = {
            "path": tiles_path.as_posix(),
            "size": int(st.st_size),
            "mtime": int(st.st_mtime),
            "sample_sha256": h_tiles.hexdigest(),
            "valhalla_json_sha256": v_json_sha,
        }
    else:
        tiles_meta = {
            "status": f"missing:{tiles_path.as_posix()}",
            "valhalla_json_sha256": v_json_sha,
        }

    baseline_meta: List[Dict[str, Any]] = []
    for fname in ("transit_stop_baseline.parquet", "transit_route_baseline.parquet"):
        bp = baseline_dir / fname
        if bp.is_file():
            bst = bp.stat()
            baseline_meta.append({"name": fname, "size": int(bst.st_size), "mtime": int(bst.st_mtime)})
        else:
            baseline_meta.append({"name": fname, "status": "missing"})

    manifest: Dict[str, Any] = {
        "schema_version": schema_version,
        "valhalla_tiles": tiles_meta,
        "transit_baseline": baseline_meta,
        "transit_reference_date": ref_date,
        "transit_reference_time": ref_time,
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
    merged_tables: Dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("tables"), dict):
                merged_tables.update(existing["tables"])
        except (OSError, ValueError) as err:
            logger.warning(f"[REG-VAL-11] Ignoring unreadable existing manifest {manifest_path}: {err}")
    if table_stats:
        merged_tables.update(table_stats)
    doc: Dict[str, Any] = {
        "graph_fingerprint": cache_info["fingerprint"],
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "fingerprint_inputs": cache_info["manifest"],
        "tables": merged_tables,
    }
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
