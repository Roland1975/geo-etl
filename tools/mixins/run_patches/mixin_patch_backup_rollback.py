# tools/mixins/run_patches/mixin_patch_backup_rollback.py
# VERSION ID: 02

from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Optional, Tuple
import zipfile

_FILE_LINE_RE = re.compile(r"([a-zA-Z0-9_./-]+\.(?:py|sql|ini|yaml)):(\d+)")


class PatchBackupRollbackMixin:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Commits patch operations with session-scoped rollback archives,
    writes detailed failure diagnostics (last_error_report.txt), and exports Git delta bundles.
    """

    @staticmethod
    def create_rollback_archive_and_commit(
        root_dir: Path,
        backups_dir: Path,
        bundle_name: str,
        virtual_fs: Dict[str, Optional[str]],
        existing_paths: List[str],
        created_paths: List[str],
    ) -> Path:
        """1. Archives original disk contents into backups_dir and commits virtual_fs changes."""
        backups_dir.mkdir(parents=True, exist_ok=True)
        stem = bundle_name.replace("_patches_bundle.zip", "").replace(".zip", "")
        backup_zip = backups_dir / f"{stem}_rollback.zip"
        manifest = {"source_bundle": bundle_name, "existing_files": existing_paths, "purge_new_files": created_paths}
        with zipfile.ZipFile(backup_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            for rel_p in existing_paths:
                disk_p = root_dir / rel_p
                if disk_p.exists() and disk_p.is_file():
                    zf.write(disk_p, arcname=f"files/{rel_p}")

        for rel_p, final_text in virtual_fs.items():
            target_p = root_dir / rel_p
            if final_text is None:
                if target_p.exists():
                    target_p.unlink()
            else:
                target_p.parent.mkdir(parents=True, exist_ok=True)
                target_p.write_text(final_text if final_text.endswith("\n") else final_text + "\n", encoding="utf-8")
        return backup_zip

    @staticmethod
    def rollback_latest_backup(
        root_dir: Path,
        backups_dir: Path,
        applied_dir: Path,
        bundles_dir: Path,
        backup_override: Optional[str] = None,
    ) -> Tuple[Path, int, int]:
        """1. Restores modified/deleted files from the latest *_rollback.zip and purges new files."""
        if backup_override and backup_override.strip():
            b_zip = Path(backup_override.strip())
            if not b_zip.is_absolute():
                b_zip = root_dir / b_zip if (root_dir / b_zip).exists() else backups_dir / b_zip.name
        else:
            cands = sorted(backups_dir.glob("*_rollback.zip"), reverse=True) if backups_dir.exists() else []
            if not cands:
                raise FileNotFoundError(f"[GLOBAL-ARC-27] No '*_rollback.zip' found in '{backups_dir.as_posix()}'.")
            b_zip = cands[0]

        if not b_zip.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-27] Rollback archive missing: '{b_zip.as_posix()}'.")

        with zipfile.ZipFile(b_zip, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            purge_list: List[str] = manifest.get("purge_new_files", [])
            restored_list: List[str] = manifest.get("existing_files", [])
            src_bundle: str = str(manifest.get("source_bundle", ""))
            for rel_new in purge_list:
                (root_dir / rel_new).unlink(missing_ok=True)
            for rel_old in restored_list:
                arc_key = f"files/{rel_old}"
                if arc_key in zf.namelist():
                    op = root_dir / rel_old
                    op.parent.mkdir(parents=True, exist_ok=True)
                    op.write_bytes(zf.read(arc_key))

        if src_bundle and (applied_dir / src_bundle).exists():
            bundles_dir.mkdir(parents=True, exist_ok=True)
            (applied_dir / src_bundle).replace(bundles_dir / src_bundle)
        b_zip.unlink(missing_ok=True)
        return b_zip, len(restored_list), len(purge_list)

    @staticmethod
    def write_error_diagnostic_report(
        root_dir: Path, logs_dir: Path, sess_id: str, failed_blocks: List[Tuple[str, str]]
    ) -> Path:
        """1. Writes full error output and +/- 10 numbered source lines per referenced file:line into logs_dir."""
        logs_dir.mkdir(parents=True, exist_ok=True)
        rep_path = logs_dir / "last_error_report.txt"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines: List[str] = ["=" * 95, f"GEO-ETL DIAGNOSTIC ERROR REPORT | Session: {sess_id} | Timestamp: {ts}", "=" * 95]
        seen_snips: set[Tuple[str, int]] = set()
        for label, raw_out in failed_blocks:
            lines.extend([f"\n--- FAILED CHECK: {label} ---", raw_out.strip()])
            for m in _FILE_LINE_RE.finditer(raw_out):
                rel_f, lno = m.group(1), int(m.group(2))
                fp = root_dir / rel_f
                if fp.exists() and fp.is_file() and (rel_f, lno) not in seen_snips:
                    seen_snips.add((rel_f, lno))
                    src_lns = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                    lo, hi = max(1, lno - 10), min(len(src_lns), lno + 10)
                    lines.append(f"\n[SOURCE CONTEXT] {rel_f}:{lno} (lines {lo}..{hi}):")
                    lines.extend(f"  {'>>' if i == lno else '  '} {i:04d} | {src_lns[i - 1]}" for i in range(lo, hi + 1))
        rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return rep_path

    @staticmethod
    def export_git_delta_report(root_dir: Path, logs_dir: Path, sess_id: str, branch: str) -> Path:
        """1. Exports full PROJECT TREE + git status delta + modified/new files into logs_dir/export_delta.txt."""
        logs_dir.mkdir(parents=True, exist_ok=True)
        out_path = logs_dir / f"export_delta_{branch.replace('/', '_')}.txt"
        st = subprocess.run(["git", "status", "-s"], cwd=root_dir.as_posix(), capture_output=True, text=True, check=False)
        status_lines = [ln for ln in st.stdout.splitlines() if ln.strip()]
        tree_files = sorted(
            p.relative_to(root_dir).as_posix()
            for d in ("config", "core", "executors", "tools", "tests", "makefiles", "docs/v1.41")
            if (root_dir / d).exists() for p in (root_dir / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts
        )
        chunks = [
            "=" * 90, f"GEO-ETL POST-IMPLEMENTATION DELTA AUDIT | Branch: {branch} | Session: {sess_id}", "=" * 90,
            "\n[1. GIT STATUS SUMMARY]", "\n".join(status_lines) if status_lines else "CLEAN WORKSPACE",
            f"\n[2. FINAL PROJECT TREE ({len(tree_files)} files)]", "\n".join(tree_files), "\n[3. MODIFIED & NEW FILES CONTENT]",
        ]
        for ln in status_lines:
            code, rel_p = ln[:2].strip(), ln[3:].strip().split(" -> ")[-1]
            fp = root_dir / rel_p
            if code != "D" and fp.exists() and fp.is_file() and fp.suffix in {".py", ".sql", ".ini", ".yaml", ".mk", ".sh"}:
                chunks.append(f"\n{'=' * 80}\n{fp.read_text(encoding='utf-8').rstrip()}")
        out_path.write_text("\n".join(chunks) + "\n", encoding="utf-8")
        print(f"📦 [DELTA EXPORT OK] Tree: {len(tree_files)} files | Delta: {len(status_lines)} entries -> {out_path.as_posix()}")
        return out_path
