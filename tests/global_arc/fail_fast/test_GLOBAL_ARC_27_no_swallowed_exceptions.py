# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_no_swallowed_exceptions.py
# VERSION ID: 03

import ast
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest
from tools.audit_workspace import AuditWorkspaceTool


class TestGlobalArc27NoSwallowedExceptions(BaseGeoETLTest):
    """[GLOBAL-ARC-27] AST Meta-Test forbidding silent catches, bare 'raise e', and untagged exceptions."""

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

        raise_err, sig_err = AuditWorkspaceTool.collect_untagged_raises_and_defaults(Path("."), target_files)
        violations.extend(raise_err)
        violations.extend(sig_err)

        bad_py = self.tmp_path / "bad_raise.py"
        bad_py.write_text(
            "def f():\n"
            "    try:\n"
            "        pass\n"
            "    except Exception as e:\n"
            "        raise e\n"
            "def g():\n"
            "    raise ValueError('untagged error')\n",
            encoding="utf-8",
        )
        neg_raise, _ = AuditWorkspaceTool.collect_untagged_raises_and_defaults(self.tmp_path, [bad_py])
        assert len(neg_raise) == 2

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-27] Exception or signature guardrail violation in production code:\n"
                + "\n".join(violations)
            )