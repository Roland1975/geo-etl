# tools/mixins/audit_fractal/mixin_workspace_scanner.py

import ast
import os
from pathlib import Path
import subprocess
from typing import Dict, List, Optional, Set, Tuple

SKIP_DIRS = {
    ".git",
    "tmp",
    "override",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "data",
    "logs",
    "venv",
    ".venv",
    "qgis_profile",
    "modules",
    "orchestrator",
}


class WorkspaceScannerMixin:
    """
    [GLOBAL-ARC-31] & [TOOL-DEVEX-06] Scans repository files, classifies categories (PROD, SQL, TOOL, TEST, INI),
    computes AST def budgets [N_DEF/MAX_DEF], and evaluates line deltas against INI and simulated ceilings.
    """

    @staticmethod
    def classify_fractal_category(rel_path: str) -> Optional[str]:
        if rel_path == "tests/conftest.py":
            return "CONFTEST"
        if rel_path.startswith(("docs/ssot/", "docs/v")) and "/yaml/specs/" in rel_path and rel_path.endswith(".yaml"):
            return "YAML_SPEC"
        if rel_path.startswith("config/ini/") and rel_path.endswith(".ini"):
            return "INI"
        if rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            return "SQL"
        if not rel_path.endswith(".py"):
            return None
        if rel_path.startswith("tests/"):
            return "TEST"
        if rel_path.startswith("tools/"):
            return "TOOL"
        if rel_path == "main.py" or rel_path.startswith(("config/", "core/", "executors/")):
            return "PROD"
        return None

    @staticmethod
    def compute_ast_def_budget(path: Path, rel_str: str) -> str:
        if not rel_str.endswith(".py") or not path.is_file():
            return "-/-"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=rel_str)
        except SyntaxError:
            return "?/-"
        if rel_str.startswith("tests/") and path.name.startswith("test_"):
            n_test = sum(
                1 for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
            )
            return f"{n_test}/1"
        n_def = sum(
            1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        )
        if rel_str.startswith(("core/mixins/", "executors/mixins/", "tools/mixins/")) and not rel_str.endswith("__init__.py"):
            max_def = "4"
        elif rel_str.startswith("core/utils/") and not rel_str.endswith("__init__.py") and rel_str.count("/") == 2:
            max_def = "0"
        elif rel_str.startswith("core/utils/") and not rel_str.endswith("__init__.py") and rel_str.count("/") > 2:
            max_def = "4"
        else:
            max_def = "-"
        return f"{n_def}/{max_def}"

    @staticmethod
    def resolve_dirty_files(root_dir: Path) -> Set[str]:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        dirty: Set[str] = set()
        for raw_ln in res.stdout.splitlines():
            if len(raw_ln) > 3:
                entry = raw_ln[3:].strip()
                if " -> " in entry:
                    entry = entry.split(" -> ", 1)[1].strip()
                dirty.add(entry.strip('"').replace("\\", "/").lstrip("/"))
        return dirty

    @classmethod
    def scan_workspace_metrics(
        cls,
        root_dir: Path,
        ini_ceilings: Dict[str, int],
        sim_ceilings: Dict[str, int],
        include_all: bool = False,
        dirty_only: bool = False,
        files_filter: Optional[List[str]] = None,
    ) -> List[Tuple[str, str, int, int, int, int, str, str]]:
        dirty_set = cls.resolve_dirty_files(root_dir) if dirty_only else set()
        flt_set = (
            {f.strip().replace("\\", "/").lstrip("/") for f in files_filter if f.strip()}
            if files_filter
            else set()
        )
        rows: List[Tuple[str, str, int, int, int, int, str, str]] = []
        if flt_set and not include_all and not dirty_only:
            candidates = [root_dir / rel for rel in sorted(flt_set)]
        else:
            candidates = []
            for cur_root, dirnames, filenames in os.walk(root_dir):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                cur_p = Path(cur_root)
                candidates.extend(cur_p / fn for fn in sorted(filenames))
        for path in candidates:
            if not path.is_file() or path.suffix not in {".py", ".sql", ".ini", ".yaml"}:
                continue
            rel_parts = path.relative_to(root_dir).parts
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            rel_str = path.relative_to(root_dir).as_posix()
            cat = cls.classify_fractal_category(rel_str)
            if cat is None:
                continue
            line_count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
            ini_max = ini_ceilings[cat]
            sim_max = sim_ceilings[cat]
            delta = line_count - sim_max
            is_near_85 = line_count * 100 >= sim_max * 85
            def_budget = cls.compute_ast_def_budget(path, rel_str)
            n_d_s, max_d_s = def_budget.split("/", 1) if "/" in def_budget else ("-", "-")
            def_over = (
                max_d_s.isdigit()
                and n_d_s.isdigit()
                and (int(n_d_s) > int(max_d_s) or (int(max_d_s) > 0 and int(n_d_s) == 0))
            )
            is_over = delta > 0 or line_count > ini_max or def_over
            status = "OVER" if is_over else ("NEAR" if is_near_85 else "OK")
            in_target = (
                (rel_str in flt_set)
                or (dirty_only and (rel_str in dirty_set or is_near_85 or is_over))
            )
            if include_all or is_over or in_target:
                rows.append((cat, rel_str, line_count, ini_max, sim_max, delta, status, def_budget))
        rows.sort(key=lambda item: (item[5], item[2]), reverse=True)
        return rows