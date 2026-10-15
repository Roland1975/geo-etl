# tests/global_arc/test_GLOBAL_ARC_22_degradation.py
# VERSION ID: 09
import duckdb
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_22_degradation_rejection(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-22] Geometric Degradation Resilience.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    # [DAG-ARCHITECTURE] Explicitly target the buildings contract to prevent BinderException STRUCT cast errors
    contract = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit", theme="buildings", feature_type="building")
    rows = [{
        "id": "'1'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.34 50.81, 4.37 50.81, 4.37 50.82, 4.34 50.82, 4.34 50.81))'))",
        "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_edge", contract, rows)
    
    processor = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.805], [8])
    processor.process_feature("mock_edge", "out_deg", "buildings", "building")
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_deg").fetchone()
    count = res[0] if res else 0
    assert count == 0, f"[GLOBAL-ARC-22] Violation: Expected 0 rows due to geometric degradation, found {count}."