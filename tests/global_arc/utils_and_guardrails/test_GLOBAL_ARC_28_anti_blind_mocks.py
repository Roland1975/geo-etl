# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_28_anti_blind_mocks.py
# VERSION ID: 04

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc28AntiBlindMocks(BaseGeoETLTest):
    """
    [GLOBAL-ARC-28] SSOT-Driven Mocks Enforcement (Meta-Test).
    Scans all test files dynamically to ensure developers (or AI) do not bypass the
    ContractMockBuilder / BaseGeoETLTest by writing raw SQL table creations or direct COPY SELECTs.
    """

    def test_GLOBAL_ARC_28_strict_mock_compliance(self) -> None:
        tests_dir = Path("tests")
        forbidden_patterns = [
            re.compile(r"CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+", re.IGNORECASE),
            re.compile(r"COPY\s*\(\s*SELECT", re.IGNORECASE),
        ]
        allowed_files = {
            "utils_mock.py",
            "base_test.py",
            "test_GLOBAL_ARC_28_anti_blind_mocks.py",
        }
        violations = []

        for py_file in sorted(tests_dir.rglob("*.py")):
            if py_file.name in allowed_files:
                continue
            clean_lines = read_code_without_comments(py_file).splitlines()
            for i, line in enumerate(clean_lines):
                if not line.strip():
                    continue
                for pattern in forbidden_patterns:
                    if pattern.search(line):
                        violations.append(f"{py_file.name} (Line {i + 1}): {line.strip()}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-28] Blind Mock Violation!\n"
                "Raw SQL mock generation detected. You MUST use ContractMockBuilder or BaseGeoETLTest to inherit the YAML SSOT.\n"
                "Violations found in:\n" + "\n".join(violations)
            )