# tools/export_codebase.py

import argparse
import os
from pathlib import Path
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.export_codebase import (
    DEFAULT_STATIC_EXCLUSIONS,
    EXCLUDED_DIRS,
    EXCLUDED_EXTS,
    EXCLUDED_FILES,
    ExportAstSummarizerMixin,
    ExportPatternMatcherMixin,
    ExportSectionWriterMixin,
    ExportStructuredSummarizerMixin,
    ExportTreeWalkerMixin,
)


class ExportCodebaseTool(
    ExportSectionWriterMixin,
    ExportAstSummarizerMixin,
    ExportStructuredSummarizerMixin,
    ExportTreeWalkerMixin,
    ExportPatternMatcherMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] OOP Codebase packaging, tree exporter, and header validation tool."""

    def execute(
        self,
        version: Optional[str] = None,
        excl_str: str = "",
        include_yaml: bool = False,
        include_all: bool = False,
        inc_str: str = "",
        tree_only: bool = False,
        out_path: str = "",
    ) -> Path:
        resolved_ver = (version or "").strip() or self.resolve_ssot_dir().name
        return self.run_export_codebase(
            version=resolved_ver,
            excl_str=excl_str,
            include_yaml=include_yaml,
            include_all=include_all,
            inc_str=inc_str,
            tree_only=tree_only,
            out_path=out_path,
        )


build_active_exclusions = ExportCodebaseTool.build_active_exclusions
get_physical_files = ExportCodebaseTool.get_physical_files
should_skip_export_file = ExportCodebaseTool.should_skip_export_file
collect_filtered_files = ExportCodebaseTool.collect_filtered_files
summarize_repo_file_ast = ExportCodebaseTool.summarize_repo_file_ast


def is_dynamically_excluded(filepath: str, excl_patterns: List[str]) -> bool:
    return bool(excl_patterns) and ExportCodebaseTool._matches_any_pattern(filepath, excl_patterns)


def is_dynamically_included(filepath: str, inc_patterns: List[str]) -> bool:
    return (not inc_patterns) or ExportCodebaseTool._matches_any_pattern(filepath, inc_patterns)


def export_codebase(
    version: Optional[str] = None,
    excl_str: str = "",
    include_yaml: bool = False,
    include_all: bool = False,
    inc_str: str = "",
    tree_only: bool = False,
    out_path: str = "",
) -> Path:
    return ExportCodebaseTool().execute(
        version=version,
        excl_str=excl_str,
        include_yaml=include_yaml,
        include_all=include_all,
        inc_str=inc_str,
        tree_only=tree_only,
        out_path=out_path,
    )


def sync_repo_tree(root_dir: Path = Path("."), version: Optional[str] = None) -> Path:
    tool = ExportCodebaseTool(root_dir=root_dir)
    clean_v = (version or "").strip()
    resolved_ver = (
        f"v{clean_v}"
        if clean_v and clean_v[0].isdigit()
        else (clean_v or tool.resolve_ssot_dir().name)
    )
    out_file = root_dir / "tmp/repo_tree.txt"
    if root_dir.resolve() == Path(".").resolve():
        return export_codebase(
            version=resolved_ver,
            include_all=True,
            tree_only=True,
            out_path=out_file.as_posix(),
        )
    sim_files: List[str] = []
    for r, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
        rel_r = "" if os.path.relpath(r, root_dir) == "." else os.path.relpath(r, root_dir)
        for f in files:
            if f in EXCLUDED_FILES or any(f.endswith(ext) for ext in EXCLUDED_EXTS):
                continue
            sim_files.append(os.path.join(rel_r, f).replace("\\", "/").lstrip("/"))
    sim_files.sort()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    build_id = clean_v if (clean_v and clean_v.startswith("b") and "-lot" in clean_v) else tool.get_current_build_id()
    ExportCodebaseTool._write_tree_only_bundle(
        out_file, build_id, sim_files, 0, include_all=True, root_dir=root_dir
    )
    return out_file


__all__ = [
    "EXCLUDED_DIRS",
    "EXCLUDED_EXTS",
    "EXCLUDED_FILES",
    "DEFAULT_STATIC_EXCLUSIONS",
    "ExportCodebaseTool",
    "is_dynamically_excluded",
    "is_dynamically_included",
    "get_physical_files",
    "build_active_exclusions",
    "should_skip_export_file",
    "collect_filtered_files",
    "summarize_repo_file_ast",
    "export_codebase",
    "sync_repo_tree",
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract GEO ETL codebase or directory tree to a single file.")
    parser.add_argument("version", nargs="?", default=None, help="Target SSOT ('ssot'), build_id, or legacy version (defaults to active SSOT & build_id)")
    parser.add_argument("--version", "-v", dest="version_opt", type=str, default=None)
    parser.add_argument("--include-yaml", "--yaml", dest="include_yaml", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--incl", "--inc", dest="inc", type=str, default="")
    parser.add_argument("--excl", type=str, default="")
    parser.add_argument("--tree-only", action="store_true")
    parser.add_argument("--out", type=str, default="")
    args = parser.parse_args()
    export_codebase(
        version=args.version_opt or args.version,
        excl_str=args.excl,
        include_yaml=args.include_yaml,
        include_all=args.all,
        inc_str=args.inc,
        tree_only=args.tree_only,
        out_path=args.out,
    )