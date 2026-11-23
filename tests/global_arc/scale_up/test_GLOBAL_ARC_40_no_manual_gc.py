# tests/global_arc/scale_up/test_GLOBAL_ARC_40_no_manual_gc.py

import ast
from pathlib import Path
from typing import List
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc40NoManualGc(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection (AST ban on gc import and gc.collect)."""

    def test_GLOBAL_ARC_40_no_manual_garbage_collection(self) -> None:
        target_files = [Path("main.py")]
        for directory in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if directory.exists():
                target_files.extend(sorted(directory.rglob("*.py")))
        violations: List[str] = []
        for py_file in target_files:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import) and any(a.name == "gc" for a in node.names):
                    violations.append(f"{rel}:{node.lineno}: forbidden 'import gc'")
                elif isinstance(node, ast.ImportFrom) and node.module == "gc":
                    violations.append(f"{rel}:{node.lineno}: forbidden 'from gc import ...'")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "collect" and isinstance(node.func.value, ast.Name) and node.func.value.id == "gc":
                    violations.append(f"{rel}:{node.lineno}: forbidden '{ast.unparse(node)}'")
        if violations:
            pytest.fail("[GLOBAL-ARC-40] Manual garbage collection detected:\n" + "\n".join(violations))