# tools/export_codebase.py
# VERSION ID: 07

import os
import argparse
import re
import fnmatch
from pathlib import Path
from typing import List

EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".vscode", ".idea",
    "env", "venv", "ENV", "venv-geo-etl", "data", "tmp", "fake_run", "qgis_profile"
}
EXCLUDED_EXTS = {".pyc", ".pyo", ".parquet", ".log"}
EXCLUDED_FILES = {"code_a_auditer.txt", "docs_overture.txt"}

DEFAULT_STATIC_EXCLUSIONS: List[str] = [
    "tools/templates/*",
    "README.md",
    "docs/guides/*",
]


def is_dynamically_excluded(filepath: str, excl_patterns: List[str]) -> bool:
    """
    Checks if a relative file path matches any exclusion pattern
    (exact path, filename, directory prefix, or glob pattern).
    """
    if not excl_patterns:
        return False

    norm_path = filepath.replace("\\", "/").lstrip("/")
    filename = Path(norm_path).name

    for raw_pat in excl_patterns:
        pat = raw_pat.strip().replace("\\", "/").strip("/")
        if not pat:
            continue
        if (
            norm_path == pat
            or filename == pat
            or norm_path.startswith(f"{pat}/")
            or fnmatch.fnmatch(norm_path, pat)
            or fnmatch.fnmatch(filename, pat)
        ):
            return True
    return False


def get_physical_files(version: str) -> List[str]:
    """
    Walks the physical directory tree without Git dependency.
    Explicitly scopes 'docs/{version}/' to the target macro-version and includes 'docs/guides/'.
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
            if rel_path.startswith(f"docs/{version}/") and not (rel_path.endswith(".yaml") or rel_path.endswith("prompt_initio.txt")):
                continue
            if rel_path.startswith("docs/guides/") and not rel_path.endswith(".md"):
                continue
            all_files.append(rel_path)

    return sorted(all_files)


def build_active_exclusions(excl_str: str, include_yaml: bool, include_all: bool) -> List[str]:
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


def _write_section_header(out_f: object, title: str) -> None:
    sep = "=" * 80 + "\n"
    getattr(out_f, "write")(f"{sep}[{title}]\n{sep}")


def export_codebase(
    version: str,
    excl_str: str = "",
    include_yaml: bool = False,
    include_all: bool = False
) -> None:
    output_dir = Path("data")
    output_dir.mkdir(parents=True, exist_ok=True)
    final_file = output_dir / f"export_geo-etl_full_{version}.txt"

    excl_patterns = build_active_exclusions(excl_str, include_yaml=include_yaml, include_all=include_all)
    mode_label = (
        "FULL ARCHIVE (all=1)" if include_all
        else ("CODE + YAML SSOT (yaml=1)" if include_yaml else "LEAN CODEBASE (Default: no YAML, no Docs/Templates)")
    )
    print(f"📦 Packaging physical project context [{mode_label}] into {final_file.as_posix()}...")
    if excl_patterns:
        print(f"🧹 Active exclusions ({len(excl_patterns)} patterns): {', '.join(excl_patterns)}")

    all_files = get_physical_files(version)
    skipped_count = 0

    with open(final_file, "w", encoding="utf-8") as out_f:
        _write_section_header(out_f, "SECTION 1: META-PROMPT")
        meta_prompt_file = Path("meta_prompt.yaml")
        if meta_prompt_file.is_file():
            out_f.write(meta_prompt_file.read_text(encoding="utf-8").strip())
        else:
            out_f.write(f"⚠️ WARNING: Meta-prompt not found at {meta_prompt_file.as_posix()}.\n")
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 2: PROJECT TREE")
        out_f.write("\n".join(all_files) + "\n\n\n")

        _write_section_header(out_f, "SECTION 3: YAML CONTRACTS")
        yaml_dir = Path(f"docs/{version}/yaml")
        if yaml_dir.is_dir():
            exported_yaml_count = 0
            for yf in sorted(yaml_dir.rglob("*.yaml")):
                if yf.is_file():
                    if is_dynamically_excluded(yf.as_posix(), excl_patterns):
                        skipped_count += 1
                        continue
                    out_f.write(f"\n\n========================================\nFILE : {yf.as_posix()}\n========================================\n")
                    out_f.write(yf.read_text(encoding="utf-8"))
                    exported_yaml_count += 1
            if exported_yaml_count == 0:
                out_f.write("\n# [LEAN EXPORT MODE] YAML Specifications & Pipeline files omitted by default (use 'make export v=... yaml=1' or 'all=1' to include).\n")
        else:
            out_f.write(f"⚠️ WARNING: YAML directory not found at {yaml_dir.as_posix()}.\n")
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 4: CODEBASE")
        include_pattern = re.compile(
            r"\.(py|ini|sql|html|sh|yaml|j2|md)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$"
        )
        for filepath in all_files:
            if (
                filepath.startswith("reg/")
                or (filepath.startswith(f"docs/{version}/yaml/") and filepath.endswith(".yaml"))
                or filepath in (f"docs/{version}/prompt_initio.txt", "meta_prompt.yaml")
            ):
                continue
            if include_pattern.search(filepath):
                if is_dynamically_excluded(filepath, excl_patterns):
                    skipped_count += 1
                    continue
                out_f.write(f"\n\n========================================\nFILE : {filepath}\n========================================\n")
                out_f.write(Path(filepath).read_text(encoding="utf-8"))
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 5: PROMPT INITIO")
        prompt_file = Path(f"docs/{version}/prompt_initio.txt")
        if prompt_file.is_file():
            out_f.write(prompt_file.read_text(encoding="utf-8").strip())
        else:
            out_f.write(f"⚠️ WARNING: Prompt file not found at {prompt_file.as_posix()}.\n")
        out_f.write("\n\n")

    print(f"✅ Physical export completed ({skipped_count} files excluded): {final_file.as_posix()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract GEO ETL codebase physically to a single file without Git.")
    parser.add_argument("version", type=str, help="Target version (e.g., v1.10)")
    parser.add_argument("--include-yaml", action="store_true", help="Include *.yaml contracts and specifications.")
    parser.add_argument("--all", action="store_true", help="Include 100% of files (YAML, README.md, docs/guides/*, tools/templates/*).")
    parser.add_argument("--excl", type=str, default="", help="Additional comma-separated exclusion patterns.")
    args = parser.parse_args()
    export_codebase(args.version, excl_str=args.excl, include_yaml=args.include_yaml, include_all=args.all)