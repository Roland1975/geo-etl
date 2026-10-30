# tools/utils_export_codebase.py
# VERSION ID: 02

import fnmatch
import os
from pathlib import Path
from typing import List

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile",
}
EXCLUDED_EXTS = {".pyc", ".pyo", ".parquet", ".log"}
EXCLUDED_FILES = {"code_a_auditer.txt", "docs_overture.txt"}
DEFAULT_STATIC_EXCLUSIONS: List[str] = [
    "tools/templates/*",
    "README.md",
    "docs/guides/*",
]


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


def is_dynamically_excluded(filepath: str, excl_patterns: List[str]) -> bool:
    return bool(excl_patterns) and _matches_any_pattern(filepath, excl_patterns)


def is_dynamically_included(filepath: str, inc_patterns: List[str]) -> bool:
    return (not inc_patterns) or _matches_any_pattern(filepath, inc_patterns)


def get_physical_files(version: str) -> List[str]:
    """
    Walks the physical directory tree without Git dependency[cite: 1].
    Explicitly scopes 'docs/{version}/' to the target macro-version and includes 'docs/guides/'[cite: 1].
    """
    all_files: List[str] = []
    for root, dirs, files in os.walk("."):
        rel_root = "" if os.path.relpath(root, ".") == "." else os.path.relpath(root, ".")
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
        if rel_root.startswith("docs"):
            parts = rel_root.split(os.sep)
            if len(parts) >= 2 and parts[1] not in (version, "guides"):
                continue
            if len(parts) >= 3 and parts[1] == version and parts[2] not in ["yaml"]:
                continue
        for file in files:
            if file in EXCLUDED_FILES or any(file.endswith(ext) for ext in EXCLUDED_EXTS):
                continue
            rel_path = os.path.join(rel_root, file).replace("\\", "/").lstrip("/")
            if rel_path.startswith(f"docs/{version}/") and not (
                rel_path.endswith(".yaml") or rel_path.endswith("prompt_initio.txt")
            ):
                continue
            if rel_path.startswith("docs/guides/") and not rel_path.endswith(".md"):
                continue
            all_files.append(rel_path)
    return sorted(all_files)


def build_active_exclusions(
    excl_str: str, include_yaml: bool, include_all: bool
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


def should_skip_export_file(
    rel_path: str,
    inc_pats: List[str],
    excl_pats: List[str],
    explicit_excl: List[str],
) -> bool:
    if not is_dynamically_included(rel_path, inc_pats):
        return True
    return is_dynamically_excluded(rel_path, explicit_excl if inc_pats else excl_pats)