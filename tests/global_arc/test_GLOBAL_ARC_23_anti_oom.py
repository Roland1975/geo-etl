# tests/global_arc/test_GLOBAL_ARC_23_anti_oom.py
# VERSION ID: 12
import duckdb
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_23_anti_oom_massive_polygon(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-23] Anti-OOM Resource Confinement.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    # Explicitly target the buildings contract to prevent BinderException STRUCT cast errors
    contract = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit", theme="buildings", feature_type="building")
    rows = [{
        "id": "'1'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))'))",
        "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_ocean", contract, rows)
    
    processor = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.81], [8], 5.0)
    processor.process_feature("mock_ocean", "out_ocean", "buildings", "building")
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_ocean").fetchone()
    count = res[0] if res else 0
    assert count == 1, "[GLOBAL-ARC-23] Anti-OOM Violation: Massive polygon was improperly dropped or clipped to 0."

def test_GLOBAL_ARC_23_connection_tracker(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-23] Anti-OOM Resource Confinement.
    Validates the ConnectionTracker singleton registers and unregisters correctly.
    """
    from core.engine import get_duckdb_connection, ConnectionTracker
    tracker = ConnectionTracker()
    tracker.active_connections.clear() # Reset for test
    
    config = {
        "engine.mode": "memory", 
        "engine.temp_dir": "data/temp_spill", 
        "engine.max_memory_per_thread": "4GB",
        "engine.max_memory_global": "4GB"
    }
    conn = get_duckdb_connection(config, "test_ctx")
    
    assert "test_ctx" in tracker.active_connections, "Connection was not registered."
    conn.close()
    assert "test_ctx" not in tracker.active_connections, "Connection was not unregistered on close."