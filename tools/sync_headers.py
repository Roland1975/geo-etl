# tools/sync_headers.py

from pathlib import Path
import sys
from typing import Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.sync_headers import (
    DOC_VER_RE,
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

    def execute(self, target_version: Optional[str] = None) -> int:
        return self.sync_all_headers(root_dir=self.root_dir, target_version=target_version)


_default_prefix = SyncHeadersTool._default_prefix
validate_file_header = SyncHeadersTool.validate_file_header
_sync_line = SyncHeadersTool._sync_line


def sync_all_headers(root_dir: Path = Path("."), target_version: Optional[str] = None) -> int:
    return SyncHeadersTool(root_dir=root_dir).execute(target_version=target_version)


__all__ = [
    "EXCLUDED_DIRS",
    "TARGET_EXTS",
    "TARGET_ROOT_FILES",
    "LINE_COMMENT_RE",
    "HTML_COMMENT_RE",
    "VERSION_LINE_RE",
    "DOC_VER_RE",
    "SyncHeadersTool",
    "_default_prefix",
    "validate_file_header",
    "_sync_line",
    "sync_all_headers",
]


if __name__ == "__main__":
    sync_all_headers()
    from tools.export_codebase import sync_repo_tree

    sync_repo_tree()