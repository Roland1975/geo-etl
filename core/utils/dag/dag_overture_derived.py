# core/utils/dag/dag_overture_derived.py

import errno
import json
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.dag.dag_run_paths import get_dag_run_dir, iter_dag_run_dirs
from core.utils.execution.exec_overture_locks import (
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)

logger = logging.getLogger(__name__)

OVERTURE_STAGE_DERIVED_SUBDIRS: Dict[str, Tuple[str, str]] = {
    "overture_build_division_store": ("divisions", "divisions_manifest.json"),
    "overture_profile_territory_rules": ("profiles", "profiles_manifest.json"),
    "overture_build_road_network": ("morphology", "road_network_manifest.json"),
    "overture_build_morphology_store": ("morphology", "morphology_manifest.json"),
    "overture_build_habitable_origins": ("routing", "origins_manifest.json"),
    "overture_build_routing_targets": ("routing", "routing_manifest.json"),
}
_DERIVED_SUBDIR_MANIFESTS: Dict[str, str] = {
    "divisions": "divisions_manifest.json",
    "profiles": "profiles_manifest.json",
    "morphology": "morphology_manifest.json",
    "routing": "routing_manifest.json",
}


def find_latest_overture_derived_run(
    config: Mapping[str, Any],
    release: str,
    dataset: str,
    required_subdirs: Sequence[str] = ("divisions", "profiles"),
    runs_base_dir: Optional[Path] = None,
    root_dir: Optional[Path] = None,
) -> Optional[Path]:
    """[GLOBAL-ARC-14] [REG-DL-03] [GLOBAL-ARC-52] Finds the newest OVERTURE_* capsule with required derived/ manifests."""
    rel, ds = str(release).strip(), str(dataset).strip()
    if not rel or not ds:
        return None
    candidates = iter_dag_run_dirs(
        config,
        runs_base_dir=runs_base_dir,
        dag_name="overture",
        glob_pattern=f"OVERTURE_*_{rel}_{ds}",
        root_dir=root_dir,
    )
    req_clean = [str(s).strip().strip("/") for s in required_subdirs if str(s).strip().strip("/")]
    for run_dir in candidates:
        derived_dir = run_dir / "derived"
        if not derived_dir.is_dir():
            continue
        all_ok = True
        for sub in req_clean:
            sub_dir = derived_dir / sub
            if sub in _DERIVED_SUBDIR_MANIFESTS:
                if not (sub_dir / _DERIVED_SUBDIR_MANIFESTS[sub]).is_file():
                    all_ok = False
                    break
            elif not (sub_dir.is_dir() and any(sub_dir.glob("*_manifest.json"))):
                all_ok = False
                break
        if all_ok:
            return run_dir
    return None


def resolve_overture_derived_root(
    config: Mapping[str, Any],
    release: Optional[str] = None,
    dataset: Optional[str] = None,
    ds_entry: Optional[Mapping[str, Any]] = None,
    root_dir: Optional[Path] = None,
    runs_base_dir: Optional[Path] = None,
    allow_legacy_fallback: bool = True,
) -> Path:
    """[GLOBAL-ARC-14] [REG-DL-03] [GLOBAL-ARC-52] Resolves capsule-first Overture derived/ root with Fail-Fast guard."""
    rel = str(release).strip().strip('"').strip("'") if release is not None and str(release).strip() else resolve_active_overture_release(config)
    ds = str(dataset).strip().strip('"').strip("'") if dataset is not None and str(dataset).strip() else str(config["global.overture_source_dataset"]).strip().strip('"').strip("'")
    ov_raw = str(config["global.overture_base_dir"]).strip().strip('"').strip("'")
    if not ov_raw:
        tagged_msg = "[GLOBAL-ARC-25] [REG-DL-03] Empty 'global.overture_base_dir' configuration value."
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    ov_p = Path(ov_raw)
    ov_base = ov_p if (ov_p.is_absolute() or root_dir is None) else (Path(root_dir) / ov_p)

    entry: Optional[Mapping[str, Any]] = ds_entry
    if entry is None:
        man_raw = resolve_overture_manifest_path(config)
        man_p = man_raw if (man_raw.is_absolute() or root_dir is None) else (Path(root_dir) / man_raw)
        if man_p.is_file():
            try:
                mdoc = json.loads(man_p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest '{man_p.as_posix()}': {exc}"
                logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            if isinstance(mdoc, dict) and str(mdoc.get("active_release") or "").strip() == rel:
                ds_map = mdoc.get("datasets")
                if isinstance(ds_map, Mapping) and isinstance(ds_map.get(ds), Mapping):
                    entry = ds_map[ds]

    derived_run_id = str(entry.get("derived_run_id") or "").strip() if isinstance(entry, Mapping) else ""
    if derived_run_id:
        cap_raw = get_dag_run_dir(config, "overture", derived_run_id, runs_base_dir=runs_base_dir)
        cap_dir = cap_raw if (cap_raw.is_absolute() or root_dir is None) else (Path(root_dir) / cap_raw)
        derived_path = cap_dir / "derived"
        if not derived_path.is_dir():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Declared Overture derived capsule missing for '{rel}/{ds}': derived_run_id='{derived_run_id}' expected at '{derived_path.as_posix()}'."
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        return derived_path

    legacy_path = ov_base / rel / ds / "derived"
    if allow_legacy_fallback and legacy_path.is_dir():
        logger.warning(f"[GLOBAL-ARC-14] [REG-DL-03] No derived_run_id declared for '{rel}/{ds}'; using transitional read-only legacy derived store at '{legacy_path.as_posix()}'.")
        return legacy_path

    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Overture derived store not found for '{rel}/{ds}' (derived_run_id unset, legacy_fallback={allow_legacy_fallback}, checked='{legacy_path.as_posix()}')."
    logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)


def materialize_derived_hardlinks(
    src_derived_dir: Path,
    dst_derived_dir: Path,
    subdirs: Optional[Sequence[str]] = None,
    overwrite: bool = False,
) -> Dict[str, int]:
    """[GLOBAL-ARC-14] [REG-DL-03] [GLOBAL-ARC-27] Zero-copy os.link materializer for derived/ subdirs (EXDEV copy2 fallback)."""
    src_root, dst_root = Path(src_derived_dir), Path(dst_derived_dir)
    if not src_root.is_dir():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] [GLOBAL-ARC-27] Source Overture derived directory missing: '{src_root.as_posix()}'."
        logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)

    target_subdirs: List[str] = (
        [str(s).strip().strip("/") for s in subdirs if str(s).strip().strip("/")]
        if subdirs is not None
        else sorted(p.name for p in src_root.iterdir() if p.is_dir() and not p.name.startswith("."))
    )
    counts: Dict[str, int] = {"linked": 0, "copied": 0, "skipped": 0}
    for sub in target_subdirs:
        src_sub, dst_sub = src_root / sub, dst_root / sub
        if not src_sub.is_dir():
            if subdirs is not None:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] [GLOBAL-ARC-27] Requested derived subdirectory missing: '{src_sub.as_posix()}'."
                logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            continue
        if dst_sub.exists() and src_sub.resolve() == dst_sub.resolve():
            continue
        dst_sub.mkdir(parents=True, exist_ok=True)
        for src_f in sorted(p for p in src_sub.iterdir() if p.is_file()):
            dst_f = dst_sub / src_f.name
            if dst_f.exists():
                if not overwrite or os.path.samefile(src_f, dst_f):
                    counts["skipped"] += 1
                    continue
                dst_f.unlink()
            try:
                os.link(src_f, dst_f)
                counts["linked"] += 1
            except OSError as exc:
                if exc.errno == errno.EXDEV:
                    logger.warning(f"[REG-DL-03] [GLOBAL-ARC-27] Cross-device EXDEV linking '{src_f.name}'; falling back to shutil.copy2.")
                    shutil.copy2(src_f, dst_f)
                    counts["copied"] += 1
                else:
                    tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-27] Hardlink failed from '{src_f.as_posix()}' to '{dst_f.as_posix()}' (errno={exc.errno}): {exc}"
                    logger.error(tagged_msg); raise OSError(exc.errno, tagged_msg) from exc
    return counts
