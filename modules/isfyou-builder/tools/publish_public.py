# tools/publish_public.py

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.base_builder import BANNED_CRS_RE, BANNED_VIOLET_HEX_CODES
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
FORBIDDEN_PARTS: Tuple[str, ...] = (
    ".vscode", ".devcontainer", ".dockerignore", "Dockerfile", "docker-compose.yml",
    "Makefile", "makefiles", "missions", "isfyou-site.txt", "portal_build.ini", ".env",
)
FORBIDDEN_EXTS: Tuple[str, ...] = (".parquet", ".geoparquet", ".gpkg", ".gz", ".db", ".sqlite", ".pem", ".key")
FORBIDDEN_PRIVATE_TOKENS: Tuple[str, ...] = (
    "private", "v1_proptech", "v2_retail", "v3_mobility", "v4_insurance", "v5_logistics", "v6_crossborder",
)
FORBIDDEN_CONTENT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("forbidden_private_offer_content", re.compile(r"\bPRIVATE_OFFER\b", re.IGNORECASE)),
    (
        "forbidden_vertical_sku_content",
        re.compile(
            r"\bV[1-6]_(?:PROPTECH|RETAIL|MOBILITY|INSURANCE|INDUSTRY_LOGISTICS|LOGISTICS|CROSSBORDER)[A-Z0-9_]*\b",
            re.IGNORECASE,
        ),
    ),
    ("forbidden_aws_key_content", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z_]{4,}\b")),
    ("forbidden_legacy_s3_content", re.compile(r"s3://geo-etl-commercial-eu-west-1|\beu-west-1\b", re.IGNORECASE)),
    (
        "forbidden_aws_cli_content",
        re.compile(r"\baws\s+(?:s3\s+(?:sync|cp|mv|rm|ls|mb|rb|presign|website)|s3api|sts|iam|configure)\b", re.IGNORECASE),
    ),
)
_LINK_RE = re.compile(r'(?:href|src)="([^"]+)"', re.IGNORECASE)


class PublishPublicTool(BaseCLITool):
    """[BUILDER-PUB-04] Pre-rsync IP confinement auditor and one-way publisher to isfyou-site (apply=0 default)."""

    def audit_public_dist(self, src_dir: Path) -> Dict[str, Any]:
        if not src_dir.is_dir():
            raise FileNotFoundError(
                f"[BUILDER-PUB-04] Missing public dist directory (run 'make build-public' first): '{src_dir.as_posix()}'."
            )
        violations: List[str] = []
        for req in REQUIRED_PUBLIC_FILES:
            if not (src_dir / req).is_file():
                violations.append(f"missing_required:{req}")

        max_bytes = int(self.config["public_scope.max_public_asset_bytes"])
        src_resolved = src_dir.resolve()
        html_files: List[Path] = []
        files_checked = 0
        for item in sorted(src_dir.rglob("*")):
            rel = item.relative_to(src_dir).as_posix()
            parts_low = {p.lower() for p in item.relative_to(src_dir).parts}
            for forb in FORBIDDEN_PARTS:
                if forb.lower() in parts_low:
                    violations.append(f"forbidden_dev_artifact:{rel}")
            if not item.is_file():
                continue
            files_checked += 1
            low_rel = rel.lower()
            if any(low_rel.endswith(ext) for ext in FORBIDDEN_EXTS):
                violations.append(f"forbidden_extension:{rel}")
            if any(tok in low_rel for tok in FORBIDDEN_PRIVATE_TOKENS):
                violations.append(f"forbidden_private_leak:{rel}")
            if item.stat().st_size > max_bytes:
                violations.append(f"oversized_public_asset:{rel} ({item.stat().st_size} B)")
            if item.suffix.lower() in (".html", ".css", ".js", ".xml", ".svg", ".txt", ".md"):
                txt = item.read_text(encoding="utf-8", errors="replace")
                if BANNED_CRS_RE.search(txt):
                    violations.append(f"banned_crs:{rel}")
                if any(hx in txt.upper() for hx in BANNED_VIOLET_HEX_CODES):
                    violations.append(f"banned_violet:{rel}")
                for code, pat in FORBIDDEN_CONTENT_PATTERNS:
                    if pat.search(txt):
                        violations.append(f"{code}:{rel}")
                if item.suffix.lower() == ".html":
                    html_files.append(item)

        for html_p in html_files:
            html_txt = html_p.read_text(encoding="utf-8")
            for raw_ref in _LINK_RE.findall(html_txt):
                ref = raw_ref.strip()
                if not ref or ref.startswith(("http://", "https://", "mailto:", "#", "data:")):
                    continue
                clean_ref = ref.split("#", 1)[0].split("?", 1)[0]
                if not clean_ref:
                    continue
                if clean_ref.startswith("/"):
                    violations.append(f"non_relative_link:{html_p.relative_to(src_dir).as_posix()}->{ref}")
                    continue
                target = (html_p.parent / clean_ref).resolve()
                if not target.is_relative_to(src_resolved):
                    violations.append(f"escaped_link:{html_p.relative_to(src_dir).as_posix()}->{ref}")
                elif not target.exists():
                    violations.append(f"broken_link:{html_p.relative_to(src_dir).as_posix()}->{ref}")

        if violations:
            msg = f"[BUILDER-PUB-04] Public IP/link confinement audit FAILED ({len(violations)} issues): {violations[:8]}"
            print(colorize(msg, ANSI_BOLD_RED))
            raise ValueError(msg)
        return {"status": "PASS", "files_checked": files_checked, "html_files_checked": len(html_files)}

    def execute(
        self,
        apply: bool = False,
        src_override: Optional[str] = None,
        dst_override: Optional[str] = None,
        audit_only: bool = False,
    ) -> Dict[str, Any]:
        if audit_only and apply:
            raise ValueError("[BUILDER-PUB-04] Cannot combine audit_only=True with apply=True.")

        src_dir = (Path(src_override) if src_override else (self.root_dir / str(self.config["paths.public_dist_dir"]))).resolve()
        if audit_only:
            print(colorize("[AUDIT-PUBLIC] MODE: audit_only=1 (AUDIT ONLY — zero rsync, zero destination access)", ANSI_BOLD_CYAN))
            audit = self.audit_public_dist(src_dir)
            print(
                colorize(
                    f"[AUDIT-PUBLIC] PASS | audited_files={audit['files_checked']} | html_files={audit['html_files_checked']} | src={src_dir.as_posix()}",
                    ANSI_BOLD_GREEN,
                )
            )
            return {
                "apply": 0,
                "audit_only": True,
                "mode": "AUDIT_ONLY",
                "src_dir": src_dir.as_posix(),
                "dst_dir": None,
                "rsync_cmd": [],
                "audit": audit,
            }

        apply_flag = 1 if apply else 0
        if apply_flag == 1:
            print(colorize("[PUBLISH-PUBLIC] MODE: apply=1 (LIVE APPLY — executing one-way rsync --delete --exclude='.git')", ANSI_BOLD_GREEN))
        else:
            print(colorize("[PUBLISH-PUBLIC] MODE: apply=0 (DRY-RUN — preview only, zero destination files modified)", ANSI_BOLD_YELLOW))

        raw_dst = dst_override if dst_override else str(self.config["paths.site_out_dir"])
        dst_dir = Path(raw_dst) if Path(raw_dst).is_absolute() else (self.root_dir / raw_dst).resolve()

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
        print(colorize(f"[PUBLISH-PUBLIC] DONE (apply={apply_flag}) | audited_files={audit['files_checked']} | dst={dst_dir.as_posix()}", done_col))
        return {
            "apply": apply_flag,
            "audit_only": False,
            "mode": "APPLY" if apply_flag == 1 else "DRY_RUN",
            "src_dir": src_dir.as_posix(),
            "dst_dir": dst_dir.as_posix(),
            "rsync_cmd": rsync_cmd,
            "audit": audit,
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
        apply=bool(args.apply),
        src_override=args.src_dir,
        dst_override=args.dst_dir,
        audit_only=bool(args.audit_only),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
