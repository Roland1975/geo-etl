# tools/publish_public.py

import argparse
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.portal_guards import (
    FORBIDDEN_CONTENT_PATTERNS as FORBIDDEN_CONTENT_PATTERNS,
    audit_public_tree,
)
from tools.base_tool import (
    ANSI_BOLD_CYAN,
    ANSI_BOLD_GREEN,
    ANSI_BOLD_RED,
    ANSI_BOLD_YELLOW,
    BaseCLITool,
    colorize,
)

REQUIRED_PUBLIC_FILES: Tuple[str, ...] = (
    "CNAME",
    "README.md",
    "index.html",
    "robots.txt",
    "sitemap.xml",
    "assets/css/site.css",
    "assets/js/site.js",
    "assets/img/logo.jpeg",
    "datasets/index.html",
    "datasets/benelux-fr-de/index.html",
    "datasets/benelux-fr-de/portal/index.html",
    "datasets/belgium-national/index.html",
    "datasets/belgium-national/portal/index.html",
    "datasets/luxembourg-greater-region/index.html",
    "datasets/luxembourg-greater-region/portal/index.html",
    "samples/index.html",
    "samples/brussels-uccle/index.html",
    "samples/arlon-lux-border/index.html",
    "legal/index.html",
    "legal/attribution/index.html",
    "legal/eula/index.html",
    "legal/privacy/index.html",
    "data/attribution/ATTRIBUTION_AND_LICENSES.txt",
    "data/eula/DIRECT_B2B_EULA_TEMPLATE.md",
    "data/privacy/PRIVACY_GDPR_STATEMENT.md",
)


class PublishPublicTool(BaseCLITool):
    """[BUILDER-PUB-04] Pre-rsync IP confinement auditor and one-way publisher to isfyou-site (apply=0 default)."""

    def audit_public_dist(self, src_dir: Path) -> Dict[str, Any]:
        if not src_dir.is_dir():
            raise FileNotFoundError(
                f"[BUILDER-PUB-04] Missing public dist directory (run 'make build-public' first): '{src_dir.as_posix()}'."
            )
        max_bytes = int(self.config["public_scope.max_public_asset_bytes"])
        violations, files_checked, html_count = audit_public_tree(src_dir, REQUIRED_PUBLIC_FILES, max_bytes)
        if violations:
            msg = f"[BUILDER-PUB-04] Public IP/link confinement audit FAILED ({len(violations)} issues): {violations[:8]}"
            print(colorize(msg, ANSI_BOLD_RED))
            raise ValueError(msg)
        return {"status": "PASS", "files_checked": files_checked, "html_files_checked": html_count}

    def execute(
        self,
        apply: bool = False,
        src_override: Optional[str] = None,
        dst_override: Optional[str] = None,
        audit_only: bool = False,
    ) -> Dict[str, Any]:
        if audit_only and apply:
            raise ValueError("[BUILDER-PUB-04] Cannot combine audit_only=True with apply=True.")

        src_dir = (
            Path(src_override) if src_override else (self.root_dir / str(self.config["paths.public_dist_dir"]))
        ).resolve()
        if audit_only:
            print(colorize("[AUDIT-PUBLIC] MODE: audit_only=1 (AUDIT ONLY — zero rsync, zero destination access)", ANSI_BOLD_CYAN))
            audit = self.audit_public_dist(src_dir)
            pass_msg = (
                f"[AUDIT-PUBLIC] PASS | audited_files={audit['files_checked']} | "
                f"html_files={audit['html_files_checked']} | src={src_dir.as_posix()}"
            )
            print(colorize(pass_msg, ANSI_BOLD_GREEN))
            return {
                "apply": 0, "audit_only": True, "mode": "AUDIT_ONLY",
                "src_dir": src_dir.as_posix(), "dst_dir": None, "rsync_cmd": [], "audit": audit,
            }

        apply_flag = 1 if apply else 0
        if apply_flag == 1:
            mode_msg = "[PUBLISH-PUBLIC] MODE: apply=1 (LIVE APPLY — executing one-way rsync --delete --exclude='.git')"
            print(colorize(mode_msg, ANSI_BOLD_GREEN))
        else:
            mode_msg = "[PUBLISH-PUBLIC] MODE: apply=0 (DRY-RUN — preview only, zero destination files modified)"
            print(colorize(mode_msg, ANSI_BOLD_YELLOW))

        raw_dst = dst_override if dst_override else str(self.config["paths.site_out_dir"])
        raw_dst_path = Path(raw_dst) if Path(raw_dst).is_absolute() else (self.root_dir / raw_dst)
        if raw_dst_path.is_symlink():
            raise ValueError(
                f"[BUILDER-PUB-04] Destination directory must not be a symlink: '{raw_dst_path.as_posix()}'."
            )
        dst_dir = raw_dst_path.resolve()
        root_resolved = self.root_dir.resolve()
        protected_dirs: List[Tuple[str, Path]] = [
            ("source", src_dir),
            ("module root", root_resolved),
            *(
                (
                    key,
                    (Path(raw_val) if Path(raw_val).is_absolute() else (self.root_dir / raw_val)).resolve(),
                )
                for key in ("sources.pins_root_dir", "sources.common_root_dir", "sources.ssot_root_dir")
                for raw_val in (str(self.config[key]).strip(),)
            ),
        ]
        for prot_label, prot_dir in protected_dirs:
            if dst_dir.is_relative_to(prot_dir) or prot_dir.is_relative_to(dst_dir):
                raise ValueError(
                    f"[BUILDER-PUB-04] Destination directory '{dst_dir.as_posix()}' must not overlap "
                    f"{prot_label} '{prot_dir.as_posix()}'."
                )

        audit = self.audit_public_dist(src_dir)
        if not dst_dir.is_dir():
            raise FileNotFoundError(
                f"[BUILDER-PUB-04] Destination public repository directory does not exist: '{dst_dir.as_posix()}'."
            )
        rsync_cmd: List[str] = [
            "rsync", "-av", "--delete", "--exclude=.git",
            *([] if apply_flag == 1 else ["--dry-run"]),
            f"{src_dir.as_posix().rstrip(os.sep)}/",
            f"{dst_dir.as_posix().rstrip(os.sep)}/",
        ]
        proc = subprocess.run(rsync_cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            err = f"[BUILDER-PUB-04] rsync failed (rc={proc.returncode}, apply={apply_flag}): {(proc.stderr or proc.stdout).strip()}"
            print(colorize(err, ANSI_BOLD_RED))
            raise RuntimeError(err)
        if proc.stdout.strip():
            print(proc.stdout.strip())
        done_col = ANSI_BOLD_GREEN if apply_flag == 1 else ANSI_BOLD_YELLOW
        done_msg = f"[PUBLISH-PUBLIC] DONE (apply={apply_flag}) | audited_files={audit['files_checked']} | dst={dst_dir.as_posix()}"
        print(colorize(done_msg, done_col))
        return {
            "apply": apply_flag, "audit_only": False, "mode": "APPLY" if apply_flag == 1 else "DRY_RUN",
            "src_dir": src_dir.as_posix(), "dst_dir": dst_dir.as_posix(), "rsync_cmd": rsync_cmd, "audit": audit,
        }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[BUILDER-PUB-04] Audit and rsync dist/public/ to isfyou-site (apply=0 default).")
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument("--apply", action="store_true", help="Execute live rsync (apply=1).")
    mode_grp.add_argument("--dry-run", action="store_true", help="Preview rsync without modifying destination (apply=0, default).")
    mode_grp.add_argument("--audit-only", action="store_true", help="Run public IP, content, and link audit only without rsync.")
    parser.add_argument("--root-dir", default=".")
    parser.add_argument("--src-dir", default=None)
    parser.add_argument("--dst-dir", default=None)
    args = parser.parse_args(argv)
    PublishPublicTool(root_dir=Path(args.root_dir)).execute(
        apply=bool(args.apply), src_override=args.src_dir, dst_override=args.dst_dir, audit_only=bool(args.audit_only),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
