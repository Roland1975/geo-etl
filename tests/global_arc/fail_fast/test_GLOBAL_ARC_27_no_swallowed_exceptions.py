# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_no_swallowed_exceptions.py
# VERSION ID: 01

import ast
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest


class TestGlobalArc27NoSwallowedExceptions(BaseGeoETLTest):
    """[GLOBAL-ARC-27] AST Meta-Test forbidding silent 'except Exception: pass' blocks in executors and processors."""

    def test_GLOBAL_ARC_27_no_swallowed_exceptions_in_executors_and_processors(self) -> None:
        target_files = sorted(Path("executors").glob("exec_*.py")) + sorted(Path("core").glob("logic_*.py"))
        assert len(target_files) > 0, "No executor or logic files found for AST inspection."

        violations = []
        for py_file in target_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_broad = (
                        node.type is None
                        or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
                    )
                    if is_broad and any(isinstance(stmt, ast.Pass) for stmt in node.body):
                        violations.append(f"{py_file.as_posix()}:{node.lineno}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-27] Silent 'except Exception: pass' detected in executors or processors:\n"
                + "\n".join(violations)
            )