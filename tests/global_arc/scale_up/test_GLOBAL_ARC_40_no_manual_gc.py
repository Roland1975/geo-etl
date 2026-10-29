# tests/global_arc/scale_up/test_GLOBAL_ARC_40_no_manual_gc.py
# VERSION ID: 01

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc40NoManualGc(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection (forbids manual gc.collect())."""

    def test_GLOBAL_ARC_40_no_manual_garbage_collection(self) -> None:
        forbidden_pattern = re.compile(r"gc\.collect\(\)")
        for directory in (Path("core"), Path("executors")):
            if not directory.exists():
                continue
            for py_file in directory.rglob("*.py"):
                if forbidden_pattern.search(read_code_without_comments(py_file)):
                    pytest.fail(
                        f"[GLOBAL-ARC-40] Architecture Violation: Manual gc.collect() found in {py_file.name}."
                    )