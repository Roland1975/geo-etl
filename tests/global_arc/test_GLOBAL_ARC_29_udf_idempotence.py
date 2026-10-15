# tests/global_arc/test_GLOBAL_ARC_29_udf_idempotence.py
# VERSION ID: 02
import duckdb
import pytest
from core.udfs_spatial import register_core_spatial_udfs

def test_GLOBAL_ARC_29_udf_idempotence(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    Ensures that registering the same UDF twice on the same connection does not crash the pipeline.
    """
    try:
        # First call successfully registers the core spatial UDFs
        register_core_spatial_udfs(memory_db)
        
        # Second call attempts to re-register the UDFs and MUST gracefully catch NotImplementedException
        register_core_spatial_udfs(memory_db)
        
    except Exception as e:
        pytest.fail(f"[GLOBAL-ARC-29] UDF Idempotence Violation. The registrar crashed on consecutive calls: {e}")