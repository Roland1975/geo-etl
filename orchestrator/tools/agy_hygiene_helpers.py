# tools/agy_hygiene_helpers.py
"""[ORCH-AGY-01] Pure Brain Store hygiene inspection and safe opt-in orphan pruning helpers."""

import math, os, shutil, time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from config.settings import CONFIG

_AGY_BRAIN_DIR_ENV: str = "AGY_BRAIN_DIR"
_INI_CONV_WARN_KEY: str = "batch.brain_conversations_warn_threshold"
_INI_ORPHAN_WARN_KEY: str = "batch.brain_orphan_warn_threshold"
_INI_MIN_AGE_KEY: str = "batch.brain_orphan_min_age_hours"


def _read_strict_key(active_cfg: Mapping[str, Any], key: str) -> Any:
    """[ORCH-AGY-01] Strictly read a required configuration key without permissive .get()."""
    try:
        return active_cfg[key]
    except KeyError as exc:
        raise KeyError(f"[ORCH-AGY-01] Missing required brain hygiene configuration key: '{key}'.") from exc


def _validate_positive_int(value: Any, name: str) -> int:
    """[ORCH-AGY-01] Validate a non-boolean integer strictly >= 1."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"[ORCH-AGY-01] {name} must be an integer >= 1, got {value!r}.")
    return int(value)


def _validate_non_negative_float(value: Any, name: str) -> float:
    """[ORCH-AGY-01] Validate a non-boolean finite float >= 0.0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) < 0.0:
        raise ValueError(f"[ORCH-AGY-01] {name} must be a finite number >= 0.0, got {value!r}.")
    return float(value)


def resolve_brain_hygiene_config(config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """[ORCH-AGY-01] Strictly resolve and validate Brain Store hygiene thresholds from INI config."""
    active_cfg: Mapping[str, Any] = CONFIG if config is None else config
    return {
        "warn_threshold": _validate_positive_int(_read_strict_key(active_cfg, _INI_CONV_WARN_KEY), _INI_CONV_WARN_KEY),
        "orphan_warn_threshold": _validate_positive_int(_read_strict_key(active_cfg, _INI_ORPHAN_WARN_KEY), _INI_ORPHAN_WARN_KEY),
        "min_age_hours": _validate_non_negative_float(_read_strict_key(active_cfg, _INI_MIN_AGE_KEY), _INI_MIN_AGE_KEY),
    }


_DEFAULT_BRAIN_HYGIENE_CFG: Dict[str, Any] = resolve_brain_hygiene_config()
DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD: int = int(_DEFAULT_BRAIN_HYGIENE_CFG["warn_threshold"])
DEFAULT_BRAIN_ORPHAN_WARN_THRESHOLD: int = int(_DEFAULT_BRAIN_HYGIENE_CFG["orphan_warn_threshold"])
DEFAULT_BRAIN_ORPHAN_MIN_AGE_HOURS: float = float(_DEFAULT_BRAIN_HYGIENE_CFG["min_age_hours"])


def _resolve_brain_dir(brain_dir: Optional[Path] = None) -> Path:
    """[ORCH-AGY-01] Resolve target AGY brain directory from explicit Path, AGY_BRAIN_DIR, or home default."""
    if brain_dir is not None:
        return Path(brain_dir)
    env_b = os.environ.get(_AGY_BRAIN_DIR_ENV, "").strip()
    return Path(env_b) if env_b else Path.home() / ".gemini/antigravity-cli/brain"


def is_worker_pid_alive(active_worker_pid: Optional[int]) -> bool:
    """[ORCH-AGY-01] Validate optional worker PID and check OS liveness (alive on 0 or PermissionError)."""
    if active_worker_pid is None:
        return False
    if isinstance(active_worker_pid, bool) or not isinstance(active_worker_pid, int) or active_worker_pid <= 0:
        raise ValueError(f"[ORCH-AGY-01] active_worker_pid must be a positive integer or None, got {active_worker_pid!r}.")
    try:
        os.kill(active_worker_pid, 0)
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, OSError):
        return False


def _scan_conv_stems(conv_dir: Path) -> Set[str]:
    """[ORCH-AGY-01] Collect non-symlink .db conversation stems via os.scandir()."""
    stems: Set[str] = set()
    try:
        with os.scandir(conv_dir) as it:
            for entry in it:
                try:
                    if entry.name.endswith(".db") and entry.is_file(follow_symlinks=False):
                        stems.add(entry.name[:-3])
                except OSError:
                    continue
    except OSError:
        return set()
    return stems


def inspect_brain_store_dirs(
    brain_dir: Optional[Path] = None, warn_threshold: Optional[int] = None,
    orphan_warn_threshold: Optional[int] = None, config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """[ORCH-AGY-01] Inspect AGY conversations and set-exact orphan brain dirs and emit a PII-free warning."""
    defaults = resolve_brain_hygiene_config(config)
    eff_warn = int(defaults["warn_threshold"]) if warn_threshold is None else _validate_positive_int(warn_threshold, "warn_threshold")
    eff_orphan_warn = int(defaults["orphan_warn_threshold"]) if orphan_warn_threshold is None else _validate_positive_int(orphan_warn_threshold, "orphan_warn_threshold")
    base_brain = _resolve_brain_dir(brain_dir)
    conv_dir, brain_names = base_brain.parent / "conversations", set()
    try:
        with os.scandir(base_brain) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False): brain_names.add(entry.name)
                except OSError: continue
    except OSError:
        brain_names = set()
    brain_dirs_count = len(brain_names)
    if conv_dir.is_dir():
        conv_stems = _scan_conv_stems(conv_dir)
        count_scope, conversations_count, orphan_brain_dirs = "conversations_db", len(conv_stems), len(brain_names - conv_stems)
    else:
        count_scope, conversations_count, orphan_brain_dirs = "brain_dirs", brain_dirs_count, 0
    conv_over, orphan_over = conversations_count > eff_warn, orphan_brain_dirs > eff_orphan_warn
    warning: Optional[str] = None
    if conv_over and orphan_over:
        warning = f"🧹 [BRAIN HYGIENE] {conversations_count} AGY convs (>{eff_warn}), {orphan_brain_dirs} orphan brain dirs (>{eff_orphan_warn}); run: make batch-agy-clean prune_orphans=1"
    elif orphan_over:
        warning = f"🧹 [BRAIN HYGIENE] {orphan_brain_dirs} orphan brain dirs (>{eff_orphan_warn}) ({conversations_count} AGY convs); run: make batch-agy-clean prune_orphans=1"
    elif conv_over:
        warning = f"🧹 [BRAIN HYGIENE] {conversations_count} AGY convs (>{eff_warn}); run: make batch-agy-clean"
    return {
        "brain_dir": base_brain.as_posix(), "conversations_dir": conv_dir.as_posix(),
        "count_scope": count_scope, "conversations_count": conversations_count,
        "brain_dirs_count": brain_dirs_count, "orphan_brain_dirs": orphan_brain_dirs,
        "warn_threshold": eff_warn, "orphan_warn_threshold": eff_orphan_warn,
        "needs_clean": conv_over or orphan_over, "warning": warning,
    }


def prune_orphan_brain_dirs(
    brain_dir: Optional[Path] = None, min_age_hours: Optional[float] = None,
    dry_run: bool = True, active_worker_pid: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None, now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """[ORCH-AGY-01] Safely preview or prune aged, confined, non-symlink orphan brain directories."""
    eff_min_age = float(resolve_brain_hygiene_config(config)["min_age_hours"]) if min_age_hours is None else _validate_non_negative_float(min_age_hours, "min_age_hours")
    eff_now = time.time() if now_ts is None else _validate_non_negative_float(now_ts, "now_ts")
    worker_alive = is_worker_pid_alive(active_worker_pid)
    if worker_alive and not dry_run:
        raise RuntimeError(f"[ORCH-AGY-01] Fail-Fast: Refusing to prune orphan brain dirs while batch worker PID={active_worker_pid} is alive; re-run with --dry-run or after worker completion.")
    base_brain = _resolve_brain_dir(brain_dir)
    conv_dir = base_brain.parent / "conversations"
    if not conv_dir.is_dir():
        raise FileNotFoundError(f"[ORCH-AGY-01] Missing conversations directory '{conv_dir.as_posix()}'; cannot distinguish active vs orphan brain directories.")
    conv_stems = _scan_conv_stems(conv_dir)
    orphan_total, skipped_recent, skipped_symlinks, min_age_sec = 0, 0, 0, eff_min_age * 3600.0
    candidates: List[str] = []
    candidate_paths: List[Tuple[str, Path]] = []
    if base_brain.is_dir():
        resolved_base = base_brain.resolve()
        with os.scandir(base_brain) as it:
            entries = sorted(it, key=lambda e: e.name)
        for entry in entries:
            try:
                if entry.is_symlink(): skipped_symlinks += 1; continue
                if not entry.is_dir(follow_symlinks=False): continue
            except OSError: continue
            if entry.name in conv_stems: continue
            orphan_total += 1
            cand_path = Path(entry.path)
            if cand_path.resolve().parent != resolved_base:
                raise RuntimeError(f"[ORCH-AGY-01] Fail-Fast: Orphan brain path escapes '{resolved_base.as_posix()}': '{cand_path.as_posix()}'.")
            try: age_sec = eff_now - float(entry.stat(follow_symlinks=False).st_mtime)
            except OSError: continue
            if age_sec < min_age_sec: skipped_recent += 1; continue
            candidates.append(entry.name); candidate_paths.append((entry.name, cand_path))
    pruned: List[str] = []
    if dry_run:
        status, blk = "DRY_RUN", (f" (blocked_by_active_worker=True, PID={active_worker_pid})" if worker_alive else "")
        msg = f"[ORCH-AGY-01] Dry-run preview{blk}: {len(candidates)}/{orphan_total} orphan brain dir(s) eligible (skipped_recent={skipped_recent}, skipped_symlinks={skipped_symlinks})."
    else:
        resolved_base = base_brain.resolve()
        for cname, cpath in candidate_paths:
            if cpath.is_symlink() or cpath.resolve().parent != resolved_base:
                raise RuntimeError(f"[ORCH-AGY-01] Fail-Fast: Refusing unsafe deletion outside '{resolved_base.as_posix()}': '{cpath.as_posix()}'.")
            shutil.rmtree(cpath); pruned.append(cname)
        status = "OK"
        msg = f"[ORCH-AGY-01] Pruned {len(pruned)}/{orphan_total} orphan brain dir(s) (skipped_recent={skipped_recent}, skipped_symlinks={skipped_symlinks})."
    return {
        "status": status, "dry_run": bool(dry_run), "blocked_by_active_worker": bool(worker_alive),
        "active_worker_pid": active_worker_pid if worker_alive else None,
        "brain_dir": base_brain.as_posix(), "conversations_dir": conv_dir.as_posix(),
        "min_age_hours": eff_min_age, "conversations_count": len(conv_stems),
        "orphan_total": orphan_total, "candidates_count": len(candidates),
        "pruned_count": len(pruned), "skipped_recent": skipped_recent,
        "skipped_symlinks": skipped_symlinks, "candidates": candidates,
        "pruned": pruned, "message": msg,
    }


__all__ = [
    "_AGY_BRAIN_DIR_ENV", "DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD", "DEFAULT_BRAIN_ORPHAN_WARN_THRESHOLD",
    "DEFAULT_BRAIN_ORPHAN_MIN_AGE_HOURS", "is_worker_pid_alive", "resolve_brain_hygiene_config",
    "inspect_brain_store_dirs", "prune_orphan_brain_dirs",
]
