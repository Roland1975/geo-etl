# tools/export_codebase.py
# VERSION ID: 10

import argparse
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
from tools.sync_headers import sync_all_headers, validate_file_header
from tools.utils_export_codebase import (
    DEFAULT_STATIC_EXCLUSIONS,
    EXCLUDED_DIRS,
    EXCLUDED_EXTS,
    EXCLUDED_FILES,
    build_active_exclusions,
    get_physical_files,
    is_dynamically_excluded,
    is_dynamically_included,
    should_skip_export_file,
)

__all__ = [
    "EXCLUDED_DIRS",
    "EXCLUDED_EXTS",
    "EXCLUDED_FILES",
    "DEFAULT_STATIC_EXCLUSIONS",
    "is_dynamically_excluded",
    "is_dynamically_included",
    "get_physical_files",
    "build_active_exclusions",
    "export_codebase",
]


def _write_section_header(out_f: object, title: str) -> None:
    sep = "=" * 80 + "\n"
    getattr(out_f, "write")(f"{sep}[{title}]\n{sep}")


def export_codebase(
    version: str,
    excl_str: str = "",
    include_yaml: bool = False,
    include_all: bool = False,
    inc_str: str = ""
) -> None:
    sync_all_headers(target_version=version)
    output_dir = Path("data")
    output_dir.mkdir(parents=True, exist_ok=True)
    final_file = output_dir / f"export_geo-etl_full_{version}.txt"

    inc_pats = [p.strip() for p in inc_str.split(",") if p.strip()]
    explicit_excl = [p.strip() for p in excl_str.split(",") if p.strip()]
    excl_pats = build_active_exclusions(excl_str, include_yaml=include_yaml, include_all=include_all)
    mode_label = (
        "FULL ARCHIVE (all=1)" if include_all
        else ("CODE + YAML SSOT (yaml=1)" if include_yaml else "LEAN CODEBASE (Default: no YAML, no Docs/Templates)")
    )
    print(f"📦 Packaging physical project context [{mode_label}] into {final_file.as_posix()}...")

    all_files = get_physical_files(version)
    skipped_count = 0
    include_re = re.compile(
        r"\.(py|ini|sql|html|sh|yaml|j2|md)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$"
    )

    with open(final_file, "w", encoding="utf-8") as out_f:
        _write_section_header(out_f, "SECTION 1: META-PROMPT")
        meta_file = Path("meta_prompt.yaml")
        if meta_file.is_file():
            meta_txt = meta_file.read_text(encoding="utf-8").strip()
            validate_file_header("meta_prompt.yaml", meta_txt)
            out_f.write(meta_txt)
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 2: PROJECT TREE")
        out_f.write("\n".join(all_files) + "\n\n\n")

        _write_section_header(out_f, "SECTION 3: YAML CONTRACTS")
        yaml_dir = Path(f"docs/{version}/yaml")
        if yaml_dir.is_dir():
            yaml_cnt = 0
            for yf in sorted(yaml_dir.rglob("*.yaml")):
                if yf.is_file():
                    rel_yf = yf.as_posix()
                    if should_skip_export_file(rel_yf, inc_pats, excl_pats, explicit_excl):
                        skipped_count += 1
                        continue
                    yf_txt = yf.read_text(encoding="utf-8").rstrip()
                    validate_file_header(rel_yf, yf_txt)
                    out_f.write(f"\n\n{yf_txt}\n")
                    yaml_cnt += 1
            if yaml_cnt == 0:
                out_f.write("\n# [LEAN EXPORT MODE] YAML Specifications & Pipeline files omitted by default.\n")
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 4: CODEBASE")
        for filepath in all_files:
            if (
                filepath.startswith("reg/")
                or (filepath.startswith(f"docs/{version}/yaml/") and filepath.endswith(".yaml"))
                or filepath in (f"docs/{version}/prompt_initio.txt", "meta_prompt.yaml")
            ):
                continue
            if include_re.search(filepath):
                if should_skip_export_file(filepath, inc_pats, excl_pats, explicit_excl):
                    skipped_count += 1
                    continue
                f_txt = Path(filepath).read_text(encoding="utf-8").rstrip()
                validate_file_header(filepath, f_txt)
                out_f.write(f"\n\n{f_txt}\n")
        out_f.write("\n\n")

        _write_section_header(out_f, "SECTION 5: PROMPT INITIO")
        prompt_file = Path(f"docs/{version}/prompt_initio.txt")
        if prompt_file.is_file():
            p_txt = prompt_file.read_text(encoding="utf-8").strip()
            validate_file_header(f"docs/{version}/prompt_initio.txt", p_txt)
            out_f.write(p_txt)
        out_f.write("\n\n")

    print(f"✅ Physical export completed ({skipped_count} files excluded): {final_file.as_posix()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract GEO ETL codebase physically to a single file without Git.")
    parser.add_argument("version", type=str, help="Target version (e.g., v1.21)")
    parser.add_argument("--include-yaml", action="store_true", help="Include *.yaml contracts and specifications.")
    parser.add_argument("--all", action="store_true", help="Include 100% of files.")
    parser.add_argument("--inc", type=str, default="", help="Comma-separated inclusion patterns.")
    parser.add_argument("--excl", type=str, default="", help="Comma-separated exclusion patterns.")
    args = parser.parse_args()
    export_codebase(
        args.version,
        excl_str=args.excl,
        include_yaml=args.include_yaml,
        include_all=args.all,
        inc_str=args.inc
    )