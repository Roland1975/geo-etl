# tests/test_GLOBAL_ARC_39_anti_deadlock.py
# VERSION ID: 02

import pytest
import re
from pathlib import Path


def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks() -> None:
    """
    [GLOBAL-ARC-39] Anti-Deadlock UDF Execution.
    Scans routing logic files to ensure no SQL execution is performed inside UDF callbacks
    (e.g., _update_progress) which would cause hard deadlocks on DuckDB.
    """
    for routing_file in [Path("core/logic_25_build_isochrones.py"), Path("core/logic_routing.py")]:
        if not routing_file.exists():
            continue
        content = routing_file.read_text(encoding="utf-8")
        match = re.search(r"def _update_progress.*?(?=^\s+def |\Z)", content, re.MULTILINE | re.DOTALL)
        if match:
            body = match.group(0)
            clean_body = "\n".join([line.split("#")[0] for line in body.splitlines()])
            if "conn.execute" in clean_body or "conn.sql" in clean_body:
                pytest.fail(
                    f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in UDF callback '_update_progress' ({routing_file.name})."
                )


def test_GLOBAL_ARC_39_no_sql_in_pure_udfs() -> None:
    """
    [GLOBAL-ARC-39] Anti-Deadlock UDF Execution.
    Dynamically scans all fractal UDF modules (core/udfs_*.py) to guarantee
    that DuckDB UDFs never execute nested SQL queries natively.
    """
    udf_files = sorted(Path("core").glob("udfs_*.py"))
    assert len(udf_files) >= 5, "Expected fractal UDF modules (core/udfs_*.py) to be present."

    for file_path in udf_files:
        content = file_path.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split("#")[0] for line in content.splitlines()])

        if "conn.execute" in clean_content or ".execute(" in clean_content or "conn.sql" in clean_content:
            pytest.fail(f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in UDF file {file_path.name}.")