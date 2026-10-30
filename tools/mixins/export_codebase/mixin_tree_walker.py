# tools/mixins/export_codebase/mixin_tree_walker.py
# VERSION ID: 02

import os
from typing import Any, List

from tools.mixins.export_codebase.mixin_pattern_matcher import (
    EXCLUDED_DIRS,
    EXCLUDED_EXTS,
    EXCLUDED_FILES,
)


class ExportTreeWalkerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Physical workspace tree walker and filter mixin."""

    @staticmethod
    def get_physical_files(version: str) -> List[str]:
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

    @classmethod
    def should_skip_export_file(
        cls: Any,
        rel_path: str,
        inc_pats: List[str],
        excl_pats: List[str],
        explicit_excl: List[str],
    ) -> bool:
        if inc_pats and not cls._matches_any_pattern(rel_path, inc_pats):
            return True
        active_excl = explicit_excl if inc_pats else excl_pats
        return bool(active_excl) and cls._matches_any_pattern(rel_path, active_excl)