# tools/mixins/run_patches/mixin_patch_bundle_loader.py
# VERSION ID: 02

from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple
import zipfile

_BUNDLE_RE = re.compile(r"^[0-9]{8}T[0-9]{6}_patches_bundle\.zip$")
DEFAULT_SESSION_ID = "7cf02118314001d7"


class PatchBundleLoaderMixin:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Manages Gemini session directories under tmp/sessions/<id>/,
    auto-organizes incoming bundles in FIFO order, and loads OPERATIONS lists in memory.
    """
    root_dir: Path

    def resolve_session_dirs(
        self, session_override: Optional[str] = None, persist_active: bool = False
    ) -> Tuple[str, Path, Path, Path, Path]:
        """
        1. Resolves active session ID from session_override, tmp/.active_session, or DEFAULT_SESSION_ID.
        2. Creates tmp/sessions/<id>/{bundles,applied,backups,logs}/ and migrates legacy tmp/ archives.
        """
        tmp_dir = self.root_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        marker = tmp_dir / ".active_session"

        if session_override and session_override.strip():
            sess_id = re.sub(r"[^a-zA-Z0-9_-]", "", session_override.strip().split("/")[-1])
            if persist_active and sess_id:
                marker.write_text(sess_id + "\n", encoding="utf-8")
        elif marker.exists() and marker.read_text(encoding="utf-8").strip():
            sess_id = marker.read_text(encoding="utf-8").strip()
        else:
            sess_id = DEFAULT_SESSION_ID
            marker.write_text(sess_id + "\n", encoding="utf-8")

        sess_root = tmp_dir / "sessions" / sess_id
        bundles_dir = sess_root / "bundles"
        applied_dir = sess_root / "applied"
        backups_dir = sess_root / "backups"
        logs_dir = sess_root / "logs"
        for d in (bundles_dir, applied_dir, backups_dir, logs_dir):
            d.mkdir(parents=True, exist_ok=True)

        legacy_backups = tmp_dir / "patch_backups"
        if legacy_backups.exists() and legacy_backups.is_dir():
            for rb in sorted(legacy_backups.glob("*_rollback.zip")):
                shutil.move(rb.as_posix(), (backups_dir / rb.name).as_posix())
            if not any(legacy_backups.iterdir()):
                legacy_backups.rmdir()

        applied_stems = {
            p.name.replace("_rollback.zip", "") for p in backups_dir.glob("*_rollback.zip")
        } | {
            p.name.replace("_patches_bundle.zip", "") for p in applied_dir.glob("*_patches_bundle.zip")
        }

        for rel_d in ("tmp", "data/tmp"):
            scan_d = self.root_dir / rel_d
            if scan_d.exists() and scan_d.is_dir():
                for f in sorted(scan_d.iterdir()):
                    if f.is_file() and _BUNDLE_RE.match(f.name):
                        stem = f.name.replace("_patches_bundle.zip", "")
                        dst_dir = applied_dir if stem in applied_stems else bundles_dir
                        shutil.move(f.as_posix(), (dst_dir / f.name).as_posix())

        return sess_id, bundles_dir, applied_dir, backups_dir, logs_dir

    def resolve_pending_patch_bundles(
        self, bundles_dir: Path, bundle_override: Optional[str] = None
    ) -> List[Path]:
        """
        1. Returns [bundle_override] if explicitly specified.
        2. Otherwise returns all unapplied *_patches_bundle.zip in bundles_dir sorted chronologically (FIFO).
        """
        if bundle_override and bundle_override.strip():
            cand = Path(bundle_override.strip())
            if not cand.is_absolute():
                cand = self.root_dir / cand
            if not cand.exists() or not cand.is_file():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-27] Specified patch bundle not found: '{cand.as_posix()}'."
                )
            return [cand]

        pending = sorted(
            [f for f in bundles_dir.iterdir() if f.is_file() and _BUNDLE_RE.match(f.name)],
            key=lambda p: p.name,
        )
        if not pending:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] No pending '*_patches_bundle.zip' found in '{bundles_dir.as_posix()}' or 'tmp/'."
            )
        return pending

    @staticmethod
    def load_bundle_operations(zip_path: Path) -> List[Dict[str, Any]]:
        """
        1. Opens the patch bundle ZIP archive and executes *_apply_batch_*.py in an isolated namespace.
        2. Validates and concatenates all OPERATIONS lists in deterministic batch order.
        """
        if not zipfile.is_zipfile(zip_path):
            raise ValueError(f"[GLOBAL-ARC-27] Invalid ZIP archive: '{zip_path.as_posix()}'.")

        all_ops: List[Dict[str, Any]] = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            batch_names = sorted(
                n for n in zf.namelist() if n.endswith(".py") and "_apply_batch_" in Path(n).name
            )
            if not batch_names:
                raise ValueError(
                    f"[GLOBAL-ARC-27] No '*_apply_batch_*.py' scripts found inside '{zip_path.name}'."
                )
            for b_name in batch_names:
                code_str = zf.read(b_name).decode("utf-8")
                ns: Dict[str, Any] = {"__name__": "_patch_batch_loader_"}
                exec(compile(code_str, b_name, "exec"), ns)
                ops = ns.get("OPERATIONS")
                if not isinstance(ops, list) or not ops:
                    raise ValueError(
                        f"[GLOBAL-ARC-27] Batch '{b_name}' lacks a non-empty OPERATIONS list."
                    )
                for idx, op in enumerate(ops):
                    if not isinstance(op, dict) or "type" not in op or "path" not in op:
                        raise ValueError(
                            f"[GLOBAL-ARC-27] Malformed operation #{idx} in '{b_name}'."
                        )
                    all_ops.append(op)
        return all_ops
