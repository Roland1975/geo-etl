# tests/test_REG_FLT_DEDUP_01_stacking.py
# VERSION ID: 03
import duckdb
import pytest
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_REG_FLT_DEDUP_01_hybrid_anti_stacking_points(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication (Points).
    Validates that identical point features sharing the microscopic H3 location
    are condensed into a single master feature, updating siblings_ids.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    
    rows = [
        {
            "id": "'uuid-alpha'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", 
            "theme": "'places'", "type": "'place'", 
            "confidence": "0.9", "misc": "{'category': 'cafe'}"
        },
        {
            "id": "'uuid-beta'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", 
            "theme": "'places'", "type": "'place'", 
            "confidence": "0.9", "misc": "{'category': 'cafe'}"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_stack_pts", contract, rows)
    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature("mock_stack_pts", "out_dedup_pts", "places", "place", ["*"], 0.0)
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_dedup_pts").fetchone()
    count = res[0] if res else 0
    assert count == 1, f"[REG-FLT-DEDUP-01] Deduplication Violation: Expected 1 clustered row, got {count}."
    
    master_row = memory_db.execute("SELECT id, siblings_ids FROM out_dedup_pts").fetchone()
    assert master_row is not None
    assert len(master_row[1]) == 1, "[REG-FLT-DEDUP-01] Siblings Array Violation: Expected 1 absorbed UUID."

def test_REG_FLT_DEDUP_01_bypass_polygons(memory_db: duckdb.DuckDBPyConnection) -> None:
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {
            "id": "'bld-alpha'", 
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))", 
            "theme": "'buildings'", "type": "'building'", 
            "confidence": "0.9", "misc": "{'class': 'residential'}"
        },
        {
            "id": "'bld-beta'", 
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))", 
            "theme": "'buildings'", "type": "'building'", 
            "confidence": "0.9", "misc": "{'class': 'residential'}"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_stack_poly", contract, rows)
    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature("mock_stack_poly", "out_dedup_poly", "buildings", "building", ["*"], 0.0, building_min_area_m2=0.0)
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_dedup_poly").fetchone()
    count = res[0] if res else 0
    assert count == 2, f"[REG-FLT-DEDUP-01] Bypass Violation: Polygons must not cluster, got {count}."