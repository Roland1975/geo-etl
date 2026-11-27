# core/utils/execution/exec_valhalla_manifest_refs.py

import json
import logging
from pathlib import Path
import re
from typing import Any, Callable, Dict, Mapping, Set, Tuple

from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows
from core.utils.config.ssot_footprint_resolver import resolve_toi_context

logger = logging.getLogger(__name__)

_H3_RES6_HEX_RE = re.compile(r"^[0-9a-f]{15}$")
_SHORT_HASH_RE = re.compile(r"^[0-9a-f]{8,}$")
_V2_DIR_HASH_RE = re.compile(r"__([0-9a-f]{8,})$")
_VALID_TABLE_KINDS = frozenset({"edges_res11", "macro_edges_res9", "transit_probes_res9", "isochrones_res9"})


def format_h3_res6_partition_filename(tile_hex: str, table_kind: str, short_hash: str) -> str:
    """[REG-VAL-11] Formats a self-describing h3_res6_v2 partition filename (<h3_res6>__<table_kind>__<hash8>.parquet)."""
    norm_tile = str(tile_hex).strip().lower()
    norm_kind = str(table_kind).strip().lower()
    norm_hash = str(short_hash).strip().lower()
    if not _H3_RES6_HEX_RE.match(norm_tile):
        logger.error(f"[REG-VAL-11] Invalid H3 Res 6 tile hex for v2 partition filename: {tile_hex!r}")
        raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 tile hex for v2 partition filename: {tile_hex!r}")
    if norm_kind not in _VALID_TABLE_KINDS:
        logger.error(f"[REG-VAL-11] Invalid Valhalla cache table_kind for v2 partition filename: {table_kind!r}")
        raise ValueError(f"[REG-VAL-11] Invalid Valhalla cache table_kind for v2 partition filename: {table_kind!r}")
    if not _SHORT_HASH_RE.match(norm_hash):
        logger.error(f"[REG-VAL-11] Invalid short_hash for v2 partition filename: {short_hash!r}")
        raise ValueError(f"[REG-VAL-11] Invalid short_hash for v2 partition filename: {short_hash!r}")
    return f"{norm_tile}__{norm_kind}__{norm_hash[:8]}.parquet"


def resolve_valhalla_cache_dir_names(
    osm_bundle_id: str,
    tiles_hash: str,
    profile_id: str,
    gtfs_bundle_hash: str,
) -> Tuple[str, str]:
    """[REG-VAL-11] Formats self-describing h3_res6_v2 graph and profile cache directory names."""
    b_id = str(osm_bundle_id).strip()
    th = str(tiles_hash).strip().lower()
    pid = str(profile_id).strip()
    gh = str(gtfs_bundle_hash).strip().lower()
    for label, val in (("osm_bundle_id", b_id), ("tiles_hash", th), ("profile_id", pid), ("gtfs_bundle_hash", gh)):
        if not val or "/" in val or "\\" in val or ".." in val:
            logger.error(f"[REG-VAL-11] Invalid {label} for Valhalla cache v2 directory name: {val!r}")
            raise ValueError(f"[REG-VAL-11] Invalid {label} for Valhalla cache v2 directory name: {val!r}")
    if not _SHORT_HASH_RE.match(th) or not _SHORT_HASH_RE.match(gh):
        logger.error(f"[REG-VAL-11] Invalid hex hash(es) for Valhalla cache v2 directory names: tiles_hash={tiles_hash!r}, gtfs_bundle_hash={gtfs_bundle_hash!r}")
        raise ValueError(f"[REG-VAL-11] Invalid hex hash(es) for Valhalla cache v2 directory names: tiles_hash={tiles_hash!r}, gtfs_bundle_hash={gtfs_bundle_hash!r}")
    return f"{b_id}__{th}", f"{pid}__{gh}"


def _collect_hashes_from_manifest_json(json_path: Path, protected: Set[str]) -> None:
    """[REG-VAL-11] Extracts tiles_hash, graph_hash, v2 dir names and active_artifacts.valhalla_cache from a manifest JSON."""
    if not json_path.is_file():
        return
    try:
        doc = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        logger.warning(f"[REG-VAL-11] Ignoring unreadable infra manifest {json_path}: {err}")
        return
    if not isinstance(doc, dict):
        return
    bundle_id = doc["osm_bundle_id"].strip() if ("osm_bundle_id" in doc and isinstance(doc["osm_bundle_id"], str) and doc["osm_bundle_id"].strip()) else ""
    for key in ("tiles_hash", "graph_hash"):
        if key in doc and isinstance(doc[key], str) and doc[key].strip():
            th = doc[key].strip()
            protected.add(th)
            if bundle_id:
                protected.add(f"{bundle_id}__{th}")
    if "active_artifacts" in doc and isinstance(doc["active_artifacts"], dict):
        vc = doc["active_artifacts"]["valhalla_cache"] if "valhalla_cache" in doc["active_artifacts"] else None
        if isinstance(vc, str) and vc.strip():
            name = Path(vc.strip()).name
            if name:
                protected.add(name)
                m_v2 = _V2_DIR_HASH_RE.search(name)
                if m_v2:
                    protected.add(m_v2.group(1))


def resolve_protected_valhalla_tiles_hashes(
    config: Mapping[str, Any],
    active_fp: str,
    fingerprint_fn: Callable[[Dict[str, Any]], Tuple[str, Dict[str, Any]]],
) -> Set[str]:
    """[REG-VAL-11] Aggregates protected infra_v3 tiles_hash dirs (v2+v1) across active_fp, infra manifests/profiles and enabled TOIs."""
    protected: Set[str] = set()
    fp_norm = active_fp.strip()
    if fp_norm:
        protected.add(fp_norm)
        m_fp = _V2_DIR_HASH_RE.search(fp_norm)
        if m_fp:
            protected.add(m_fp.group(1))
        else:
            active_bundle = str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
            if active_bundle:
                protected.add(f"{active_bundle}__{fp_norm}")

    if "global.infra_manifest_path" in config:
        im_raw = str(config["global.infra_manifest_path"]).strip().strip('"').strip("'")
        if im_raw:
            im_path = Path(im_raw)
            _collect_hashes_from_manifest_json(im_path, protected)
            profiles_dir = im_path.parent / "profiles"
            if profiles_dir.is_dir():
                for pf in sorted(profiles_dir.glob("*.json")):
                    _collect_hashes_from_manifest_json(pf, protected)

    if "global.perimeters_toi_cfg_csv" in config:
        perim_raw = str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'")
        perim_path = Path(perim_raw) if perim_raw else None
        if perim_path is not None and perim_path.is_file():
            rows = load_ssot_csv_rows(perim_path.parent).get(perim_path.name, [])
            seen_tuples: Set[Tuple[str, str, str]] = set()
            for row in rows:
                if row["enabled"].strip().lower() != "true":
                    continue
                spec = resolve_toi_context(config, toi_slug=row["toi_slug"].strip(), require_enabled=True)
                if spec is None:
                    continue
                key_t = (str(spec["osm_bundle_id"]), str(spec["default_gtfs_profile"]), str(spec["active_countries_pipe"]))
                if key_t in seen_tuples:
                    continue
                seen_tuples.add(key_t)
                alt_cfg: Dict[str, Any] = dict(config)
                alt_cfg["global.active_osm_bundle"] = spec["osm_bundle_id"]
                alt_cfg["global.active_gtfs_profile"] = spec["default_gtfs_profile"]
                alt_cfg["global.active_countries"] = list(spec["active_countries"])
                alt_cfg.pop("global.transit_reference_date", None)
                alt_cfg.pop("global.transit_reference_time", None)
                try:
                    fp_val, _ = fingerprint_fn(alt_cfg)
                    fp_v = fp_val.strip()
                    if fp_v:
                        protected.add(fp_v)
                        protected.add(f"{spec['osm_bundle_id']}__{fp_v}")
                except (FileNotFoundError, KeyError, ValueError, OSError) as err:
                    logger.warning(
                        f"[REG-VAL-11] Skipping unmaterialized perimeter bundle/profile "
                        f"({spec['osm_bundle_id']}, {spec['default_gtfs_profile']}): {err}"
                    )
    return protected
