# tools/export_codebase.py
# VERSION ID: 13

import argparse
from pathlib import Path
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.export_codebase import (
    DEFAULT_STATIC_EXCLUSIONS,
    EXCLUDED_DIRS,
    EXCLUDED_EXTS,
    EXCLUDED_FILES,
    ExportPatternMatcherMixin,
    ExportSectionWriterMixin,
    ExportTreeWalkerMixin,
)


class ExportCodebaseTool(
    ExportSectionWriterMixin,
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
        resolved_ver = (version or "").strip() or self.get_latest_version()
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
    "export_codebase",
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract GEO ETL codebase or directory tree to a single file.")
    parser.add_argument("version", nargs="?", default=None, help="Target version (e.g., v1.47; defaults to latest)")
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