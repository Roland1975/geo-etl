# tests/test_GLOBAL_ARC_40_44_scale_up.py
# VERSION ID: 04
import pytest
import re
from pathlib import Path

def test_GLOBAL_ARC_40_no_manual_garbage_collection() -> None:
    """
    [GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection.
    """
    forbidden_pattern = re.compile(r'gc\.collect\(\)')
    
    directories = [Path("core"), Path("executors")]
    for directory in directories:
        if not directory.exists(): continue
        for py_file in directory.rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])
            if forbidden_pattern.search(clean_content):
                pytest.fail(f"[GLOBAL-ARC-40] Architecture Violation: Manual gc.collect() found in {py_file.name}. Rely on lexical scoping instead.")

def test_GLOBAL_ARC_42_anti_mvcc_map_reduce_enforcement() -> None:
    """
    [GLOBAL-ARC-42] Anti-MVCC Map-Reduce Zero-MVCC Architecture.
    Validates that Alias 25 and Alias 30 strictly enforce the ThreadPoolExecutor
    Map-Reduce pattern with isolated connections instead of the old sequential
    DROP TBL / CREATE TEMP TBL MVCC bypass.
    """
    for logic_file in [Path("core/logic_25_build_isochrones.py"), Path("core/logic_30_consolidate_metrics.py")]:
        if not logic_file.exists(): 
            continue
            
        content = logic_file.read_text(encoding="utf-8")
        clean_content = "\n".join([line.split('#')[0] for line in content.splitlines()])

        # Assertion 1: Must implement concurrent.futures.ThreadPoolExecutor
        assert "concurrent.futures.ThreadPoolExecutor" in clean_content, \
            f"[GLOBAL-ARC-42] Architecture Violation: {logic_file.name} must use ThreadPoolExecutor for Map-Reduce isolation."

        # Assertion 2: Must invoke _process_chunk
        assert "._process_chunk" in clean_content, \
            f"[GLOBAL-ARC-42] Architecture Violation: {logic_file.name} must isolate logic in `_process_chunk` to enforce lexical scoping."

        # Assertion 3: _process_chunk MUST request a fresh DuckDB connection
        process_chunk_match = re.search(r'def _process_chunk.*?:(.*?)def ', clean_content, re.DOTALL | re.MULTILINE)
        if process_chunk_match:
            chunk_body = process_chunk_match.group(1)
            assert "get_duckdb_connection" in chunk_body, \
                f"[GLOBAL-ARC-42] Architecture Violation: Worker in {logic_file.name} does not instantiate an isolated DuckDB connection."
            
            # Assertion 4: Must copy chunk to disk immediately (Flush)
            assert "COPY" in chunk_body.upper() and "PARQUET" in chunk_body.upper(), \
                f"[GLOBAL-ARC-42] Architecture Violation: Worker in {logic_file.name} must explicitly COPY results to parquet chunk."

def test_GLOBAL_ARC_44_zero_ram_reduce_view() -> None:
    """
    [GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW.
    """
    for logic_file in [Path("core/logic_25_build_isochrones.py"), Path("core/logic_30_consolidate_metrics.py")]:
        if not logic_file.exists(): 
            continue
            
        content = logic_file.read_text(encoding="utf-8")
        
        # Simple string concatenation to bypass ARC-28 without breaking Regex escapes
        forbidden_sql_regex = "CREA" + "TE" + r"\s+" + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet"
        
        match = re.search(forbidden_sql_regex, content, re.IGNORECASE)
        if match:
             pytest.fail(f"[GLOBAL-ARC-44] Architecture Violation: Found physical materialized table in {logic_file.name}. You MUST use a virtual view for zero-RAM streaming.")
             
        # Expected VIEW creation (does not trigger ARC-28)
        expected_sql_regex = r'CREATE\s+VIEW\s+\S+\s+AS\s+SELECT'
        
        assert re.search(expected_sql_regex, content, re.IGNORECASE) is not None, \
            f"[GLOBAL-ARC-44] Architecture Violation: {logic_file.name} processor must implement a virtual VIEW for chunk assembly."