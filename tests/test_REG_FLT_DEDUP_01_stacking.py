# tests/test_REG_FLT_DEDUP_01_stacking.py
# VERSION ID: TST51
import duckdb
import pytest
from core.logic_step_2 import Step2Processor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

@pytest.fixture
def memory_db() -> duckdb.DuckDBPyConnection:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    return conn

def test_REG_FLT_DEDUP_01_hybrid_anti_stacking_points(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication (Points).
    Validates that identically categorized point features sharing the exact microscopic H3 (Res 15) 
    location are condensed into a single master feature.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    
    rows = [
        {
            "id": "'uuid-alpha'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", 
            "theme": "'places'", "type": "'place'", 
            "misc": "{'confidence': 0.9}", "qgis_misc_str": "'{\"primary\": \"cafe\"}'"
        },
        {
            "id": "'uuid-beta'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", 
            "theme": "'places'", "type": "'place'", 
            "misc": "{'confidence': 0.9}", "qgis_misc_str": "'{\"primary\": \"cafe\"}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_stack_pts", contract, rows)
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_stack_pts", "out_dedup_pts", "places", "place", ["*"], 0.0)
    
    res_total = memory_db.execute("SELECT COUNT(*) FROM out_dedup_pts").fetchone()
    count = res_total[0] if res_total else 0
    assert count == 1, f"[REG-FLT-DEDUP-01] Deduplication Violation: Expected 1 clustered row for points, got {count}."
    
    master_row = memory_db.execute("SELECT id, siblings_ids FROM out_dedup_pts").fetchone()
    assert master_row is not None
    assert len(master_row[1]) == 1, "[REG-FLT-DEDUP-01] Siblings Array Violation: Expected 1 absorbed UUID."

def test_REG_FLT_DEDUP_01_bypass_polygons(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication (Polygons).
    Validates that Polygons are strictly bypassed to avoid topological collision.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
    
    rows = [
        {
            "id": "'bld-alpha'", 
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))", 
            "theme": "'buildings'", "type": "'building'", 
            "misc": "{'class': 'residential'}", "qgis_misc_str": "'{\"class\": \"residential\"}'"
        },
        {
            "id": "'bld-beta'", 
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))", 
            "theme": "'buildings'", "type": "'building'", 
            "misc": "{'class': 'residential'}", "qgis_misc_str": "'{\"class\": \"residential\"}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_stack_poly", contract, rows)
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_stack_poly", "out_dedup_poly", "buildings", "building", ["*"], 0.0, building_min_area_m2=0.0)
    
    res_total = memory_db.execute("SELECT COUNT(*) FROM out_dedup_poly").fetchone()
    count = res_total[0] if res_total else 0
    assert count == 2, f"[REG-FLT-DEDUP-01] Deduplication Bypass Violation: Expected 2 distinct rows for polygons, got {count}."