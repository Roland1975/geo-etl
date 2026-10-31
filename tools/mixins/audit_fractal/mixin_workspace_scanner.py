# tools/mixins/audit_fractal/mixin_workspace_scanner.py
# VERSION ID: 01

from pathlib import Path
from typing import Dict, List, Optional, Tuple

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
}


class WorkspaceScannerMixin:
    """
    [GLOBAL-ARC-31] Scans repository files, classifies categories (PROD, SQL, TOOL, TEST, INI),
    and computes line deltas against INI and simulated ceilings.
    """

    @staticmethod
    def classify_fractal_category(rel_path: str) -> Optional[str]:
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

    @classmethod
    def scan_workspace_metrics(
        cls,
        root_dir: Path,
        ini_ceilings: Dict[str, int],
        sim_ceilings: Dict[str, int],
        include_all: bool = False,
    ) -> List[Tuple[str, str, int, int, int, int, str]]:
        rows: List[Tuple[str, str, int, int, int, int, str]] = []
        for path in sorted(root_dir.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".sql", ".ini"}:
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
            status = "OVER" if delta > 0 else ("NEAR" if delta >= -10 else "OK")
            if include_all or delta > 0 or line_count > ini_max:
                rows.append((cat, rel_str, line_count, ini_max, sim_max, delta, status))
        rows.sort(key=lambda item: (item[5], item[2]), reverse=True)
        return rows