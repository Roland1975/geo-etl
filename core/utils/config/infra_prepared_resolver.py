# core/utils/config/infra_prepared_resolver.py

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence


def resolve_active_infra_prepared_dir(
    config: Mapping[str, Any],
    drop_override: Optional[str] = None,
) -> Optional[Path]:
    """[GLOBAL-ARC-32] Resolves the active prepared infra directory from config or active symlink."""
    if "global.infra_prepared_dir" not in config:
        return None
    raw_base = str(config["global.infra_prepared_dir"]).strip().strip('"').strip("'")
    if not raw_base:
        return None
    base_dir = Path(raw_base)
    if drop_override is not None and drop_override.strip():
        cand = base_dir / drop_override.strip().strip('"').strip("'")
        return cand if cand.is_dir() else None
    if "global.active_infra_drop" in config:
        drop_id = str(config["global.active_infra_drop"]).strip().strip('"').strip("'")
        if drop_id:
            cand = base_dir / drop_id
            if cand.is_dir():
                return cand
    active_link = base_dir / "active"
    if active_link.is_dir():
        return active_link.resolve()
    return None


def load_infra_prepared_manifest(
    config: Mapping[str, Any],
    drop_override: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """[GLOBAL-ARC-32] Loads and validates schema_version=='infra_prepared_v1' from infra_prepared_manifest.json."""
    prep_dir = resolve_active_infra_prepared_dir(config, drop_override=drop_override)
    if prep_dir is None:
        return None
    manifest_path = prep_dir / "infra_prepared_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(
            f"[GLOBAL-ARC-32] Invalid JSON in infra prepared manifest '{manifest_path.as_posix()}': {exc}"
        ) from exc
    if not isinstance(payload, dict) or "schema_version" not in payload or payload["schema_version"] != "infra_prepared_v1":
        raise ValueError(
            f"[GLOBAL-ARC-32] Unsupported infra prepared manifest schema_version in '{manifest_path.as_posix()}' (expected 'infra_prepared_v1')."
        )
    return payload


def resolve_infra_prepared_osm_pbf(
    config: Mapping[str, Any],
    bundle_id: str,
    rows: Sequence[Mapping[str, str]],
    legacy_pbf_path: Path,
) -> List[Path]:
    """[GLOBAL-ARC-32] [REG-VAL-11] Resolves single pre-merged infra prepared PBF or preserves legacy OSM PBF paths."""
    is_prepared = bundle_id == "benelux_fr_de__osm" or any(
        r["pbf_filename"].strip() == "benelux_fr_de__osm.osm.pbf" for r in rows
    )
    if is_prepared:
        prep_dir = resolve_active_infra_prepared_dir(config)
        if prep_dir is None:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-32] Active infra prepared directory not found for OSM bundle '{bundle_id}'."
            )
        return [prep_dir / "benelux_fr_de__osm.osm.pbf"]
    return [legacy_pbf_path] if len(rows) == 1 else [legacy_pbf_path.parent / r["pbf_filename"].strip() for r in rows]


def resolve_infra_prepared_gtfs_source_path(
    config: Mapping[str, Any],
    gtfs_root: Optional[Path],
    release_tag: str,
    folder_name: str,
) -> Path:
    """[GLOBAL-ARC-32] [REG-GTFS-01] Resolves legacy raw GTFS path when provided, otherwise prepared gtfs_normalized/."""
    leg_dir: Optional[Path] = None
    if gtfs_root is not None:
        leg_dir = gtfs_root / release_tag / folder_name
        if leg_dir.is_dir():
            return leg_dir
        leg_zip = gtfs_root / release_tag / f"{folder_name}.zip"
        if leg_zip.is_file():
            return leg_zip
    candidates: List[Path] = []
    if "global.infra_prepared_dir" in config:
        raw_base = str(config["global.infra_prepared_dir"]).strip().strip('"').strip("'")
        if raw_base:
            base_dir = Path(raw_base)
            fn_low = folder_name.strip().lower()
            candidates = [base_dir / release_tag / "gtfs_normalized" / fn_low]
            if "global.active_infra_drop" in config:
                drop_id = str(config["global.active_infra_drop"]).strip().strip('"').strip("'")
                if drop_id:
                    candidates.append(base_dir / drop_id / "gtfs_normalized" / fn_low)
            candidates.append(base_dir / "active" / "gtfs_normalized" / fn_low)
            for cand in candidates:
                if cand.is_dir():
                    return cand
    if leg_dir is not None:
        return leg_dir
    return candidates[0] if candidates else Path(release_tag) / "gtfs_normalized" / folder_name.strip().lower()
