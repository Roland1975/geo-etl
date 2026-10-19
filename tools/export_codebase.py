# tools/export_codebase.py
# VERSION ID: 06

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

# Default static exclusions to preserve LLM token quota during standard coding sessions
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
        if norm_path == pat or filename == pat:
            return True
        if norm_path.startswith(f"{pat}/"):
            return True
        if fnmatch.fnmatch(norm_path, pat) or fnmatch.fnmatch(filename, pat):
            return True

    return False


def get_physical_files(version: str) -> List[str]:
    """
    Walks the physical directory tree without Git dependency.
    Explicitly scopes 'docs/{version}/' to the target macro-version and includes 'docs/guides/'.
    """
    all_files: List[str] = []

    for root, dirs, files in os.walk("."):
        rel_root = os.path.relpath(root, ".")
        if rel_root == ".":
            rel_root = ""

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

            if rel_path.startswith(f"docs/{version}/"):
                if not (rel_path.endswith(".yaml") or rel_path.endswith("prompt_initio.txt")):
                    continue
            elif rel_path.startswith("docs/guides/"):
                if not rel_path.endswith(".md"):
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
        "FULL ARCHIVE (all=1)"
        if include_all
        else ("CODE + YAML SSOT (yaml=1)" if include_yaml else "LEAN CODEBASE (Default: no YAML, no Docs/Templates)")
    )
    print(f"📦 Packaging physical project context [{mode_label}] into {final_file.as_posix()}...")
    if excl_patterns:
        print(f"🧹 Active exclusions ({len(excl_patterns)} patterns): {', '.join(excl_patterns)}")

    all_files = get_physical_files(version)
    skipped_count = 0

    with open(final_file, "w", encoding="utf-8") as out_f:
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 1: META-PROMPT]\n")
        out_f.write("================================================================================\n")

        meta_prompt_file = Path("meta_prompt.yaml")
        if meta_prompt_file.is_file():
            with open(meta_prompt_file, "r", encoding="utf-8") as f:
                out_f.write(f.read().strip())
        else:
            warning_msg = f"⚠️ WARNING: Meta-prompt not found at {meta_prompt_file.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
        out_f.write("\n\n")

        out_f.write("================================================================================\n")
        out_f.write("[SECTION 2: PROJECT TREE]\n")
        out_f.write("================================================================================\n")
        for filepath in all_files:
            out_f.write(f"{filepath}\n")
        out_f.write("\n\n")

        out_f.write("================================================================================\n")
        out_f.write("[SECTION 3: YAML CONTRACTS]\n")
        out_f.write("================================================================================\n")

        yaml_dir = Path(f"docs/{version}/yaml")
        if yaml_dir.is_dir():
            yaml_files = sorted(yaml_dir.rglob("*.yaml"))
            exported_yaml_count = 0
            for yf in yaml_files:
                if yf.is_file():
                    if is_dynamically_excluded(yf.as_posix(), excl_patterns):
                        skipped_count += 1
                        continue
                    out_f.write(f"\n\n========================================\nFILE : {yf.as_posix()}\n========================================\n")
                    with open(yf, "r", encoding="utf-8") as src_f:
                        out_f.write(src_f.read())
                    exported_yaml_count += 1
            if exported_yaml_count == 0:
                out_f.write("\n# [LEAN EXPORT MODE] YAML Specifications & Pipeline files omitted by default (use 'make export v=... yaml=1' or 'all=1' to include).\n")
        else:
            warning_msg = f"⚠️ WARNING: YAML directory not found at {yaml_dir.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
        out_f.write("\n\n")

        out_f.write("================================================================================\n")
        out_f.write("[SECTION 4: CODEBASE]\n")
        out_f.write("================================================================================\n")

        include_pattern = re.compile(
            r"\.(py|ini|sql|html|sh|yaml|j2|md)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$"
        )

        for filepath in all_files:
            if filepath.startswith("reg/"):
                continue
            if filepath.startswith(f"docs/{version}/yaml/") and filepath.endswith(".yaml"):
                continue
            if filepath == f"docs/{version}/prompt_initio.txt":
                continue
            if filepath == "meta_prompt.yaml":
                continue

            if include_pattern.search(filepath):
                if is_dynamically_excluded(filepath, excl_patterns):
                    skipped_count += 1
                    continue
                out_f.write(f"\n\n========================================\nFILE : {filepath}\n========================================\n")
                with open(filepath, "r", encoding="utf-8") as src_f:
                    out_f.write(src_f.read())
        out_f.write("\n\n")

        out_f.write("================================================================================\n")
        out_f.write("[SECTION 5: PROMPT INITIO]\n")
        out_f.write("================================================================================\n")

        prompt_file = Path(f"docs/{version}/prompt_initio.txt")
        if prompt_file.is_file():
            with open(prompt_file, "r", encoding="utf-8") as prompt_f:
                out_f.write(prompt_f.read().strip())
        else:
            warning_msg = f"⚠️ WARNING: Prompt file not found at {prompt_file.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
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