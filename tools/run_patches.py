# tools/run_patches.py
# VERSION ID: 04

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from typing import List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.run_patches import (
    PatchBackupRollbackMixin,
    PatchBundleLoaderMixin,
    PatchDryRunMixin,
)
from tools.sync_headers import sync_all_headers


class RunPatchesTool(
    PatchBackupRollbackMixin,
    PatchDryRunMixin,
    PatchBundleLoaderMixin,
    BaseCLITool,
):
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Session-Scoped FIFO Transactional Patch Applicator,
    Rollback Manager, Compact QA Tollgate & Post-Implementation Delta Exporter.
    """

    def run_quiet_checks(self, session_override: Optional[str] = None) -> int:
        """
        1. Runs workspace, fractal, mypy, and pytest in silent mode (4-line summary).
        2. On failure, writes detailed context to tmp/sessions/<id>/logs/last_error_report.txt.
        """
        sess_id, _, _, _, logs_dir = self.resolve_session_dirs(session_override)
        cmds = (
            ("1. WORKSPACE", [sys.executable, "tools/audit_workspace.py"]),
            ("2. FRACTAL  ", [sys.executable, "tools/audit_fractal.py"]),
            ("3. MYPY     ", [sys.executable, "-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"]),
            ("4. PYTEST   ", [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", "tests/"]),
        )
        failed_blocks: List[Tuple[str, str]] = []
        for label, cmd in cmds:
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("OVER" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            tail = r.stdout.strip().splitlines()[-1] if (r.stdout.strip() and label.startswith(("3.", "4."))) else ("OK" if ok else "FAIL")
            print(f"{label} : {tail if ok else 'FAIL'}")
            if not ok:
                raw_err = (r.stdout + "\n" + r.stderr).strip()
                failed_blocks.append((label.strip(), raw_err))
                print(raw_err)
        if failed_blocks:
            rep = self.write_error_diagnostic_report(self.root_dir, logs_dir, sess_id, failed_blocks)
            print(f"📄 [ERROR REPORT] {rep.relative_to(self.root_dir).as_posix()}")
            return 1
        return 0

    def execute(
        self,
        bundle_override: Optional[str] = None,
        rollback: bool = False,
        session_override: Optional[str] = None,
        set_session: Optional[str] = None,
        status_only: bool = False,
        export_delta: bool = False,
        run_checks: bool = True,
        check_branch: bool = False,
    ) -> Path:
        """
        1. Resolves active Gemini session directory under tmp/sessions/<id>/.
        2. Applies pending FIFO bundles (or rolls back / exports delta) and runs sync_headers + check-q.
        """
        if set_session or status_only:
            sess_id, b_dir, a_dir, bk_dir, _ = self.resolve_session_dirs(
                set_session if set_session else session_override,
                persist_active=bool(set_session),
            )
            pend = [p.name for p in sorted(b_dir.glob("*.zip"))]
            appl = [p.name for p in sorted(a_dir.glob("*.zip"))]
            pend_str = ", ".join(pend) if pend else "none"
            last_app = appl[-1] if appl else "none"
            print(
                f"🗂️ [SESSION ACTIVE] ID: {sess_id} | Dir: tmp/sessions/{sess_id}/ "
                f"(Pending: {len(pend)} [{pend_str}] | Applied: {len(appl)} [last: {last_app}] | Backups: {len(list(bk_dir.glob('*.zip')))})"
            )
            return b_dir

        sess_id, bundles_dir, applied_dir, backups_dir, logs_dir = self.resolve_session_dirs(session_override)
        branch = self.get_active_git_branch(self.root_dir)
        if export_delta:
            return self.export_git_delta_report(self.root_dir, logs_dir, sess_id, branch)

        if rollback:
            b_zip, n_rest, n_purged = self.rollback_latest_backup(
                self.root_dir, backups_dir, applied_dir, bundles_dir, backup_override=bundle_override
            )
            print(
                f"⏪ [ROLLBACK OK] Session: {sess_id} | Branch: {branch} | Restored: {n_rest} "
                f"| Purged: {n_purged} ({b_zip.name})"
            )
            if run_checks and (self.root_dir / "tools/audit_workspace.py").exists():
                sync_all_headers(root_dir=self.root_dir)
                if self.run_quiet_checks(sess_id) != 0:
                    sys.exit(1)
            return b_zip

        pending_zips = self.resolve_pending_patch_bundles(bundles_dir, bundle_override=bundle_override)
        last_backup = backups_dir
        for zip_path in pending_zips:
            ops = self.load_bundle_operations(zip_path)
            virtual_fs, existing_paths, created_paths = self.simulate_operations_in_memory(self.root_dir, ops)
            last_backup = self.create_rollback_archive_and_commit(
                self.root_dir, backups_dir, zip_path.name, virtual_fs, existing_paths, created_paths
            )
            if zip_path.parent != applied_dir and zip_path.exists():
                shutil.move(zip_path.as_posix(), (applied_dir / zip_path.name).as_posix())
            print(
                f"✅ [PATCH OK] Session: {sess_id} | Bundle: {zip_path.name} | Branch: {branch} "
                f"| Ops: {len(ops)} (Mod/Del: {len(existing_paths)}, New: {len(created_paths)}) "
                f"| Backup: {last_backup.name}"
            )

        if run_checks and (self.root_dir / "tools/audit_workspace.py").exists():
            sync_all_headers(root_dir=self.root_dir)
            if self.run_quiet_checks(sess_id) != 0:
                sys.exit(1)
        return last_backup


def main() -> None:
    parser = argparse.ArgumentParser(description="Session-Scoped FIFO Patch Applicator & Rollback.")
    parser.add_argument("--bundle", type=str, default=None, help="Optional path to zip bundle.")
    parser.add_argument("--session", type=str, default=None, help="Target Gemini session ID.")
    parser.add_argument("--set-session", type=str, default=None, help="Set active Gemini session ID.")
    parser.add_argument("--status", action="store_true", help="Display active session queue status.")
    parser.add_argument("--rollback", action="store_true", help="Rollback latest applied patch bundle.")
    parser.add_argument("--check-q", action="store_true", help="Run compact 4-line QA tollgate.")
    parser.add_argument("--export-delta", action="store_true", help="Export post-implementation Git delta.")
    parser.add_argument("--no-check", action="store_true", help="Skip automatic check-q after patch.")
    args = parser.parse_args()
    tool = RunPatchesTool()
    if args.check_q:
        sys.exit(tool.run_quiet_checks(session_override=args.session))
    tool.execute(
        bundle_override=args.bundle,
        rollback=bool(args.rollback),
        session_override=args.session,
        set_session=args.set_session,
        status_only=bool(args.status),
        export_delta=bool(args.export_delta),
        run_checks=not bool(args.no_check),
    )


__all__ = ["RunPatchesTool", "main"]

if __name__ == "__main__":
    main()
