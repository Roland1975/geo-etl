# tools/mixins/export_codebase/mixin_pattern_matcher.py

import fnmatch
from pathlib import Path
from typing import List

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea", ".gemini", ".devcontainer",
    "env", "venv", ".venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile",
    "override", "logs", "previous", "_archive", "modules", "orchestrator",
}
EXCLUDED_EXTS = {".pyc", ".pyo", ".parquet", ".log"}
EXCLUDED_FILES = {"code_a_auditer.txt", "docs_overture.txt", ".env", ".gitignore", ".dockerignore", ".gitkeep"}
DEFAULT_STATIC_EXCLUSIONS: List[str] = [
    "tools/templates/*",
    "README.md",
    "docs/guides/*",
    "docs/missions/*",
]


class ExportPatternMatcherMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Glob inclusion and exclusion pattern matcher mixin."""

    @staticmethod
    def _matches_any_pattern(filepath: str, patterns: List[str]) -> bool:
        norm_path = filepath.replace("\\", "/").lstrip("/")
        filename = Path(norm_path).name
        for raw_pat in patterns:
            pat = raw_pat.strip().replace("\\", "/").strip("/")
            if pat and (
                norm_path == pat
                or filename == pat
                or norm_path.startswith(f"{pat}/")
                or fnmatch.fnmatch(norm_path, pat)
                or fnmatch.fnmatch(filename, pat)
            ):
                return True
        return False

    @staticmethod
    def build_active_exclusions(
        excl_str: str = "", include_yaml: bool = False, include_all: bool = False
    ) -> List[str]:
        patterns: List[str] = []
        if not include_all:
            patterns.extend(DEFAULT_STATIC_EXCLUSIONS)
            if not include_yaml:
                patterns.append("*.yaml")
        for p in excl_str.split(","):
            clean = p.strip()
            if clean and clean not in patterns:
                patterns.append(clean)
        return patterns