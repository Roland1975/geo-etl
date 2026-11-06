# tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_pure_udfs.py
# VERSION ID: 03

from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc39NoSqlInPureUdfs(BaseGeoETLTest):
    """[GLOBAL-ARC-39] Dynamically scans all core/udfs/udfs_*.py modules to forbid nested SQL queries."""

    def test_GLOBAL_ARC_39_no_sql_in_pure_udfs(self) -> None:
        udf_files = sorted(Path("core/udfs").glob("udfs_*.py"))
        assert len(udf_files) >= 5, "Expected fractal UDF modules (core/udfs/udfs_*.py) to be present."

        for file_path in udf_files:
            clean_content = read_code_without_comments(file_path)
            if "conn.execute" in clean_content or ".execute(" in clean_content or "conn.sql" in clean_content:
                pytest.fail(
                    f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in UDF file {file_path.name}."
                )
