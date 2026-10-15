# tests/reg/test_REG_GEN_GEO_01_bbox.py
# VERSION ID: 09
import duckdb
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_GEN_GEO_01_bbox_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEN-GEO-01] Strict BBOX Pre-Filtering.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    # [DAG-ARCHITECTURE] Explicitly target the places contract to prevent BinderException STRUCT cast errors
    contract = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit", theme="places", feature_type="place")
    rows = [
        {"id": "'in'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe'}"},
        {"id": "'out'", "geometry": "ST_GeomFromText('POINT(2.35 48.85)')", "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe'}"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_plc", contract, rows)
    
    processor = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [8])
    processor.process_feature("mock_plc", "out_bbox", "places", "place")
    
    res_in = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'in'").fetchone()
    count_in = res_in[0] if res_in else 0
    
    res_out = memory_db.execute("SELECT COUNT(*) FROM out_bbox WHERE id = 'out'").fetchone()
    count_out = res_out[0] if res_out else 0
    
    assert count_in == 1, "[REG-GEN-GEO-01] Spatial Filter Violation: Entity inside TOI was dropped."
    assert count_out == 0, "[REG-GEN-GEO-01] Spatial Filter Violation: Entity outside TOI survived."