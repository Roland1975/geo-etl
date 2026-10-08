# tests/test_GLOBAL_ARC_39_anti_deadlock.py
# VERSION ID: 01
import pytest
import re
from pathlib import Path

def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks() -> None:
    """
    [GLOBAL-ARC-39] Anti-Deadlock UDF Execution.
    Scans logic files to ensure no SQL execution is performed inside UDF callbacks 
    (e.g., _update_progress) which would cause hard deadlocks on DuckDB.
    """
    routing_file = Path("core/logic_routing.py")
    if routing_file.exists():
        content = routing_file.read_text(encoding="utf-8")
        
        # Isolate the _update_progress method
        match = re.search(r'def _update_progress.*?(?=^\s+def |\Z)', content, re.MULTILINE | re.DOTALL)
        if match:
            body = match.group(0)
            
            # Strip comments to avoid false positives
            clean_body = "\n".join([line.split('#')[0] for line in body.splitlines()])
            
            if "conn.execute" in clean_body or "conn.sql" in clean_body:
                pytest.fail("[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in UDF callback '_update_progress'.")

def test_GLOBAL_ARC_39_no_sql_in_pure_udfs() -> None:
    """
    [GLOBAL-ARC-39] Anti-Deadlock UDF Execution.
    DuckDB UDFs must never execute SQL queries natively.
    """
    udf_files = [Path("core/udfs_spatial.py"), Path("core/udfs_matrix.py")]
    
    for file_path in udf_files:
        if not file_path.exists():
            continue
            
        content = file_path.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
        
        if "conn.execute" in clean_content or ".execute(" in clean_content:
            pytest.fail(f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in UDF file {file_path.name}.")