# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_no_swallowed_exceptions.py
# VERSION ID: 02

import ast
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest


class TestGlobalArc27NoSwallowedExceptions(BaseGeoETLTest):
    """[GLOBAL-ARC-27] AST Meta-Test forbidding silent 'except Exception: pass' across 100% of production code."""

    def test_GLOBAL_ARC_27_no_swallowed_exceptions_in_executors_and_processors(self) -> None:
        target_files = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                target_files.extend(sorted(folder.rglob("*.py")))

        assert len(target_files) > 0, "No production Python files found for AST inspection."

        violations = []
        for py_file in target_files:
            if not py_file.exists():
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_broad = (
                        node.type is None
                        or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
                    )
                    if is_broad and any(isinstance(stmt, (ast.Pass, ast.Continue)) for stmt in node.body):
                        violations.append(f"{py_file.as_posix()}:{node.lineno}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-27] Silent 'except Exception: pass/continue' detected in production code:\n"
                + "\n".join(violations)
            )