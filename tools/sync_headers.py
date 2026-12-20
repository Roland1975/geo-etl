# tools/sync_headers.py

import argparse
from pathlib import Path
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.sync_headers import (
    EXCLUDED_DIRS,
    HTML_COMMENT_RE,
    LINE_COMMENT_RE,
    TARGET_EXTS,
    TARGET_ROOT_FILES,
    VERSION_LINE_RE,
    HeaderRegexMixin,
    HeaderSynchronizerMixin,
    HeaderValidatorMixin,
)


class SyncHeadersTool(
    HeaderSynchronizerMixin, HeaderValidatorMixin, HeaderRegexMixin, BaseCLITool
):
    """[GLOBAL-ARC-31] OOP 1-line relative-path header synchronization tool (forbids obsolete VERSION ID headers)."""

    def execute(self, target_version: Optional[str] = None, sync_tree: bool = True) -> int:
        if not Path(self.root_dir).is_dir():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-31] [GLOBAL-ARC-27] Root directory does not exist: '{self.root_dir}'."
            )
        updated = self.sync_all_headers(root_dir=self.root_dir, target_version=target_version)
        if sync_tree:
            from tools.export_codebase import sync_repo_tree

            sync_repo_tree(root_dir=self.root_dir, version=target_version)
        return updated


_default_prefix = SyncHeadersTool._default_prefix
validate_file_header = SyncHeadersTool.validate_file_header
_sync_line = SyncHeadersTool._sync_line


def sync_all_headers(
    root_dir: Path = Path("."),
    target_version: Optional[str] = None,
    sync_tree: bool = False,
) -> int:
    return SyncHeadersTool(root_dir=root_dir).execute(
        target_version=target_version, sync_tree=sync_tree
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="[GLOBAL-ARC-31] Synchronize 1-line relative-path headers and optionally tmp/repo_tree.txt."
    )
    parser.add_argument("--no-tree", action="store_true", help="Skip tmp/repo_tree.txt regeneration (fast header-only sync).")
    parser.add_argument("--version", type=str, default=None, help="Optional target documentation version.")
    parser.add_argument("--root-dir", type=str, default=None, help="Target repository root directory (default: current directory).")
    args = parser.parse_args(argv)
    SyncHeadersTool(root_dir=Path(args.root_dir) if args.root_dir else Path(".")).execute(
        target_version=args.version, sync_tree=not args.no_tree
    )
    return 0


__all__ = [
    "EXCLUDED_DIRS",
    "TARGET_EXTS",
    "TARGET_ROOT_FILES",
    "LINE_COMMENT_RE",
    "HTML_COMMENT_RE",
    "VERSION_LINE_RE",
    "SyncHeadersTool",
    "_default_prefix",
    "validate_file_header",
    "_sync_line",
    "sync_all_headers",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())