# tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py

from pathlib import Path
import re
from typing import List, Set

_FORBIDDEN_DOC_REFS = (
    "tools/run_patches.py", "tools/night_auditor.py", "tools/run_om_agy.py",
    "config/nights_missions", "make night-audit", "export_table_to_parquet",
    "make agy-inv", "make agy-run", "make agy-tail", "make agy-stop", "make batch-migrate-lots",
    "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage",
)
_EXPLICIT_REPO_PATH_RE = re.compile(
    r"(?<![a-zA-Z0-9_./-])((?:core|executors|tools|config|tests)/[a-zA-Z0-9_/-]+\.(?:py|sql|yaml|ini|csv|sh))\b"
)
_OBSOLETE_VER_RE = re.compile(r"\bv1\.(?:5\d|60|61)\b")
_BANNED_OFF_RE = re.compile(r"(?:`OFF`|\"OFF\"|'OFF'|OFF\|OFF)")
_OBSOLETE_COUNT_RE = re.compile(r"\b(?:23/23|23\s+CSV|25\s+CSV|25-CSV|25\s+guides?|01\.\.25)\b", re.IGNORECASE)
_LEGACY_ACTIVATE_RE = re.compile(r"\bmake\s+(?:activate\b|[a-z-]+-activate\b[^\n`]*\baliases=)")
_MAKE_CMD_RE = re.compile(r"(?:`|^\s*(?:\$\s*)?|&&\s*)make\s+([a-zA-Z][a-zA-Z0-9_-]*)\b", re.MULTILINE)
_MK_TARGET_RE = re.compile(r"^([a-zA-Z0-9_-]+)\s*:(?!=)", re.MULTILINE)


class DocCoherenceAuditorMixin:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Mechanical documentation coherence auditor (versions, sentinels, counts, Makefile targets)."""

    @staticmethod
    def _collect_makefile_targets(root_dir: Path) -> Set[str]:
        targets: Set[str] = set()
        mk_files = [root_dir / "Makefile"] if (root_dir / "Makefile").is_file() else []
        if (root_dir / "makefiles").is_dir():
            mk_files.extend(sorted((root_dir / "makefiles").glob("*.mk")))
        for mf in mk_files:
            targets.update(_MK_TARGET_RE.findall(mf.read_text(encoding="utf-8", errors="replace")))
        return targets

    @classmethod
    def collect_doc_coherence_issues(cls, root_dir: Path) -> List[str]:
        ver_dirs = sorted(d.name for d in (root_dir / "docs").glob("v*.*") if d.is_dir()) if (root_dir / "docs").is_dir() else []
        if not ver_dirs:
            return []
        latest_ver = ver_dirs[-1]
        targets = [
            root_dir / p
            for p in ("meta_prompt.yaml", "README.md", f"docs/{latest_ver}/prompt_initio.txt")
            if (root_dir / p).is_file()
        ] + [
            f
            for sub, pat in (("docs/prompts", "*.txt"), ("docs/guides", "*.md"), (f"docs/{latest_ver}/yaml", "*.yaml"))
            if (root_dir / sub).is_dir()
            for f in sorted((root_dir / sub).rglob(pat))
        ]
        check_disk = (root_dir / "Makefile").is_file()
        mk_targets = cls._collect_makefile_targets(root_dir) if check_disk else set()
        issues: List[str] = []
        for tf in targets:
            rel, txt = tf.relative_to(root_dir).as_posix(), tf.read_text(encoding="utf-8", errors="replace")
            issues.extend(f"{rel}: obsolete version path 'docs/{m}/' (expected 'docs/{latest_ver}/')" for m in re.findall(r"docs/(v\d+\.\d+)/", txt) if m != latest_ver)
            if latest_ver == "v1.62":
                issues.extend(f"{rel}: obsolete version mention '{m}' (expected '{latest_ver}')" for m in sorted(set(_OBSOLETE_VER_RE.findall(txt))))
            issues.extend(f"{rel}: obsolete removed reference '{b}'" for b in _FORBIDDEN_DOC_REFS if b in txt)
            for m_off in sorted(set(_BANNED_OFF_RE.findall(txt))):
                if "interdit" not in txt.lower() and "forbidden" not in txt.lower() and "banni" not in txt.lower():
                    issues.append(f"{rel}: banned OFF sentinel '{m_off}' (use NONE)")
            issues.extend(f"{rel}: obsolete counter '{m}'" for m in sorted(set(_OBSOLETE_COUNT_RE.findall(txt))))
            if any(_LEGACY_ACTIVATE_RE.search(ln) for ln in txt.splitlines() if "alias silencieux" not in ln.lower()):
                issues.append(f"{rel}: legacy 'make activate' or 'aliases=' CLI syntax (use 'make <dag>-activate stages=...')")
            if mk_targets:
                for m_tgt in sorted(set(_MAKE_CMD_RE.findall(txt))):
                    if m_tgt not in mk_targets and m_tgt not in ("curl", "gcc", "install"):
                        issues.append(f"{rel}: unknown Makefile target 'make {m_tgt}'")
            if check_disk:
                issues.extend(f"{rel}: dangling file path '{p}'" for p in sorted(set(_EXPLICIT_REPO_PATH_RE.findall(txt))) if not (root_dir / p).exists())
        return issues
