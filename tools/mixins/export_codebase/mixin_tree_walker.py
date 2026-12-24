# tools/mixins/export_codebase/mixin_tree_walker.py

import ast
import os
from pathlib import Path
import re
from typing import Any, List, Tuple

from tools.base_tool import resolve_ssot_dir
from tools.mixins.export_codebase.mixin_pattern_matcher import EXCLUDED_DIRS, EXCLUDED_EXTS, EXCLUDED_FILES

_TAG_RE = re.compile(r"\[(?:(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+|[A-Z]{2,}-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)\]")
_EPHEMERAL_MISSION_RE = re.compile(r"^docs/missions/(?:0[5-9]\d|[1-9]\d\d)_")


class ExportTreeWalkerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Physical workspace tree walker and inclusion/exclusion filter mixin."""

    @staticmethod
    def get_physical_files(version: str = "", root_dir: Path = Path(".")) -> List[str]:
        base_root = Path(root_dir)
        ssot_sub = (
            version
            if (version and (base_root / "docs" / version).is_dir())
            else resolve_ssot_dir(base_root).name
        )
        all_files: List[str] = []
        for root, dirs, files in os.walk(base_root):
            rel_raw = os.path.relpath(root, base_root)
            rel_root = "" if rel_raw == "." else rel_raw
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            if rel_root.startswith("docs"):
                parts = rel_root.split(os.sep)
                if (len(parts) >= 2 and parts[1] not in (ssot_sub, "guides", "prompts", "missions", "architecture")) or (len(parts) >= 3 and parts[1] == ssot_sub and parts[2] not in ["yaml"]):
                    continue
            for file in files:
                if file in EXCLUDED_FILES or any(file.endswith(ext) for ext in EXCLUDED_EXTS):
                    continue
                rel_path = os.path.join(rel_root, file).replace("\\", "/").lstrip("/")
                if (rel_path.startswith(("docs/ssot/", "docs/v")) and not (rel_path.endswith(".yaml") or rel_path.endswith("prompt_initio.txt"))) or (rel_path.startswith("docs/guides/") and not rel_path.endswith(".md")) or (rel_path.startswith("docs/architecture/") and not rel_path.endswith(".md")) or (rel_path.startswith("docs/prompts/") and not rel_path.endswith(".txt")) or (rel_path.startswith("docs/missions/") and (not rel_path.endswith(".md") or bool(_EPHEMERAL_MISSION_RE.match(rel_path)))):
                    continue
                if file == "__init__.py":
                    raw_i = (base_root / rel_path).read_text(encoding="utf-8", errors="replace")
                    if not _TAG_RE.search(raw_i) and not re.search(r"^\s*(?:async\s+)?(?:def|class)\b", raw_i, re.MULTILINE):
                        if "__all__" not in raw_i:
                            continue
                        if "/mixins/" in rel_path:
                            try:
                                init_tree: Any = ast.parse(raw_i, filename=rel_path)
                            except SyntaxError:
                                init_tree = None
                            if init_tree is not None and not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in ast.walk(init_tree)):
                                all_vals = [
                                    st.value.elts for st in init_tree.body
                                    if isinstance(st, ast.Assign)
                                    and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets)
                                    and isinstance(st.value, (ast.List, ast.Tuple))
                                ]
                                if len(all_vals) == 1 and len(all_vals[0]) == 1:
                                    continue
                all_files.append(rel_path)
        return sorted(all_files)

    @classmethod
    def should_skip_export_file(cls: Any, rel_path: str, inc_pats: List[str], excl_pats: List[str], explicit_excl: List[str]) -> bool:
        if inc_pats and not cls._matches_any_pattern(rel_path, inc_pats):
            return True
        active_excl = explicit_excl if inc_pats else excl_pats
        return bool(active_excl) and cls._matches_any_pattern(rel_path, active_excl)

    @classmethod
    def collect_filtered_files(
        cls: Any,
        version: str,
        inc_str: str = "",
        excl_str: str = "",
        include_yaml: bool = False,
        include_all: bool = False,
        root_dir: Path = Path("."),
    ) -> Tuple[List[str], int]:
        inc_pats = [p.strip() for p in inc_str.split(",") if p.strip()]
        explicit_excl = [p.strip() for p in excl_str.split(",") if p.strip()]
        excl_pats = cls.build_active_exclusions(excl_str, include_yaml=include_yaml, include_all=include_all)
        selected: List[str] = []
        skipped_count = 0
        for rel_path in cls.get_physical_files(version, root_dir=root_dir):
            if cls.should_skip_export_file(rel_path, inc_pats, excl_pats, explicit_excl):
                skipped_count += 1
            else:
                selected.append(rel_path)
        if inc_pats and not selected:
            raise ValueError(f"[TOOL-DEVEX-04] Fail-Fast: No repository files matched inclusion filter incl='{inc_str}'.")
        return selected, skipped_count
