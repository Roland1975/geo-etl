# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_no_direct_connect.py
# VERSION ID: 02

from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc23NoDirectConnect(BaseGeoETLTest):
    """[GLOBAL-ARC-1] & [GLOBAL-ARC-23] Static Meta-Test: DuckDB Connection Factory Confinement."""

    def test_GLOBAL_ARC_23_no_direct_duckdb_connect(self) -> None:
        target_files = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                target_files.extend(sorted(folder.rglob("*.py")))

        violations = []
        for py_file in target_files:
            if not py_file.exists() or py_file.as_posix() == "core/engine.py":
                continue
            clean_code = read_code_without_comments(py_file)
            for line_no, line in enumerate(clean_code.splitlines(), start=1):
                if "duckdb.connect(" in line:
                    violations.append(f"{py_file.as_posix()}:{line_no}: {line.strip()}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-1] & [GLOBAL-ARC-23] Direct 'duckdb.connect(' call detected outside core/engine.py:\n"
                + "\n".join(violations)
            )