# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py
# VERSION ID: 03

import ast
from pathlib import Path
from typing import Dict, List
import pytest

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest


class TestGlobalArc31WorkspaceIntegrity(BaseGeoETLTest):
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-25] Verifies workspace integrity, tools <= 100 lines, and INI-driven production line ceiling."""

    def test_GLOBAL_ARC_31_workspace_and_line_ceiling_integrity(self) -> None:
        max_prod_lines = int(CONFIG["global.fractal_max_lines_prod"])
        max_tools_lines = (
            int(CONFIG["global.fractal_max_lines_tools"])
            if "global.fractal_max_lines_tools" in CONFIG else 100
        )
        prod_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "tools") if Path(d).exists() for p in sorted(Path(d).rglob("*.py"))
        ]
        violations: List[str] = []
        stem_map: Dict[str, List[str]] = {}

        for py_file in prod_py:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            if py_file.name != "__init__.py":
                stem_map.setdefault(py_file.stem, []).append(rel)

            lines = py_file.read_text(encoding="utf-8").splitlines()
            limit = max_tools_lines if rel.startswith("tools/") else max_prod_lines
            if len(lines) > limit:
                violations.append(
                    f"{rel}: {len(lines)} lines (exceeds limit={limit})"
                )

            mod_dot = rel[:-3].replace("/", ".")
            tree = ast.parse("\n".join(lines), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == mod_dot:
                    violations.append(f"{rel}:{node.lineno}: circular self-import from '{mod_dot}'")

        for stem, paths in stem_map.items():
            if len(paths) > 1:
                violations.append(f"Duplicate module stem '{stem}': {paths}")

        for mk_file in ("01_pipeline_devex.mk", "02_datalake_valhalla.mk", "03_qa_release.mk"):
            if not (Path("makefiles") / mk_file).exists():
                violations.append(f"Missing makefiles/{mk_file}")

        if violations:
            pytest.fail("[GLOBAL-ARC-31] Workspace integrity violation:\n  - " + "\n  - ".join(violations))