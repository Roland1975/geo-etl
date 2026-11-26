# core/utils/config/datalake_manifest_resolver.py

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence


def resolve_active_datalake_dir(
    config: Mapping[str, Any],
    drop_override: Optional[str] = None,
) -> Optional[Path]:
    """[GLOBAL-ARC-32] Resolves the active Silver Data Lake directory from config or active symlink."""
    if "global.datalake_base_dir" not in config:
        return None
    raw_base = str(config["global.datalake_base_dir"]).strip().strip('"').strip("'")
    if not raw_base:
        return None
    base_dir = Path(raw_base)
    if drop_override is not None and drop_override.strip():
        cand = base_dir / drop_override.strip().strip('"').strip("'")
        return cand if cand.is_dir() else None
    if "global.active_datalake_drop" in config:
        drop_id = str(config["global.active_datalake_drop"]).strip().strip('"').strip("'")
        if drop_id:
            cand = base_dir / drop_id
            if cand.is_dir():
                return cand
    active_link = base_dir / "active"
    if active_link.is_dir():
        return active_link.resolve()
    return None


def load_datalake_manifest(
    config: Mapping[str, Any],
    drop_override: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """[GLOBAL-ARC-32] Loads and validates schema_version=='datalake_v1' from datalake_manifest.json."""
    dl_dir = resolve_active_datalake_dir(config, drop_override=drop_override)
    if dl_dir is None:
        return None
    manifest_path = dl_dir / "datalake_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"[GLOBAL-ARC-32] Invalid JSON in datalake manifest '{manifest_path.as_posix()}': {exc}") from exc
    if not isinstance(payload, dict) or "schema_version" not in payload or payload["schema_version"] != "datalake_v1":
        raise ValueError(
            f"[GLOBAL-ARC-32] Unsupported datalake manifest schema_version in '{manifest_path.as_posix()}' (expected 'datalake_v1')."
        )
    return payload


def resolve_datalake_osm_pbf(
    config: Mapping[str, Any],
    bundle_id: str,
    rows: Sequence[Mapping[str, str]],
    legacy_pbf_path: Path,
) -> List[Path]:
    """[GLOBAL-ARC-32] [REG-VAL-11] Resolves single pre-merged Silver PBF or preserves legacy OSM PBF paths."""
    is_silver = bundle_id == "datalake_benelux_fr_de" or any(
        r["pbf_filename"].strip() == "datalake_benelux_fr_de.osm.pbf" for r in rows
    )
    if is_silver:
        dl_dir = resolve_active_datalake_dir(config)
        if dl_dir is None:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-32] Active Silver Data Lake directory not found for OSM bundle '{bundle_id}'."
            )
        return [dl_dir / "datalake_benelux_fr_de.osm.pbf"]
    return [legacy_pbf_path] if len(rows) == 1 else [legacy_pbf_path.parent / r["pbf_filename"].strip() for r in rows]


def resolve_datalake_gtfs_source_path(
    config: Mapping[str, Any],
    gtfs_root: Optional[Path],
    release_tag: str,
    folder_name: str,
) -> Path:
    """[GLOBAL-ARC-32] [REG-GTFS-01] Resolves legacy Bronze GTFS path when provided, otherwise Silver gtfs_normalized/."""
    leg_dir: Optional[Path] = None
    if gtfs_root is not None:
        leg_dir = gtfs_root / release_tag / folder_name
        if leg_dir.is_dir():
            return leg_dir
        leg_zip = gtfs_root / release_tag / f"{folder_name}.zip"
        if leg_zip.is_file():
            return leg_zip
    candidates: List[Path] = []
    if "global.datalake_base_dir" in config:
        raw_base = str(config["global.datalake_base_dir"]).strip().strip('"').strip("'")
        if raw_base:
            base_dir = Path(raw_base)
            fn_low = folder_name.strip().lower()
            candidates = [base_dir / release_tag / "gtfs_normalized" / fn_low]
            if "global.active_datalake_drop" in config:
                drop_id = str(config["global.active_datalake_drop"]).strip().strip('"').strip("'")
                if drop_id:
                    candidates.append(base_dir / drop_id / "gtfs_normalized" / fn_low)
            candidates.append(base_dir / "active" / "gtfs_normalized" / fn_low)
            for cand in candidates:
                if cand.is_dir():
                    return cand
    if leg_dir is not None:
        return leg_dir
    return candidates[0] if candidates else Path(release_tag) / "gtfs_normalized" / folder_name.strip().lower()
