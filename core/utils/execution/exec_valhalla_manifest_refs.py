# core/utils/execution/exec_valhalla_manifest_refs.py

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Set, Tuple

from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows
from core.utils.config.ssot_footprint_resolver import resolve_toi_context

logger = logging.getLogger(__name__)


def _collect_hashes_from_manifest_json(json_path: Path, protected: Set[str]) -> None:
    """[REG-VAL-11] Extracts tiles_hash, graph_hash and active_artifacts.valhalla_cache dir name from a manifest JSON."""
    if not json_path.is_file():
        return
    try:
        doc = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        logger.warning(f"[REG-VAL-11] Ignoring unreadable infra manifest {json_path}: {err}")
        return
    if not isinstance(doc, dict):
        return
    for key in ("tiles_hash", "graph_hash"):
        if key in doc and isinstance(doc[key], str) and doc[key].strip():
            protected.add(doc[key].strip())
    if "active_artifacts" in doc and isinstance(doc["active_artifacts"], dict):
        vc = doc["active_artifacts"]["valhalla_cache"] if "valhalla_cache" in doc["active_artifacts"] else None
        if isinstance(vc, str) and vc.strip():
            name = Path(vc.strip()).name
            if name:
                protected.add(name)


def resolve_protected_valhalla_tiles_hashes(
    config: Mapping[str, Any],
    active_fp: str,
    fingerprint_fn: Callable[[Dict[str, Any]], Tuple[str, Dict[str, Any]]],
) -> Set[str]:
    """[REG-VAL-11] Aggregates protected infra_v3 tiles_hash dirs across active_fp, infra manifests/profiles and enabled TOIs."""
    protected: Set[str] = set()
    if active_fp.strip():
        protected.add(active_fp.strip())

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
                    if fp_val.strip():
                        protected.add(fp_val.strip())
                except (FileNotFoundError, KeyError, ValueError, OSError) as err:
                    logger.warning(
                        f"[REG-VAL-11] Skipping unmaterialized perimeter bundle/profile "
                        f"({spec['osm_bundle_id']}, {spec['default_gtfs_profile']}): {err}"
                    )
    return protected
