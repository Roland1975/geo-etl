# tests/test_REG_FLT_DEDUP_01_stacking.py
# VERSION ID: TST41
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

def test_REG_FLT_DEDUP_01_hybrid_anti_stacking(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication.
    Validates that 3 identically categorized features sharing the exact same microscopic H3 (Res 15) 
    location are condensed into a single master feature, while preserving the lost UUIDs in `siblings_ids`.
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
        },
        {
            "id": "'uuid-gamma'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", 
            "theme": "'places'", "type": "'place'", 
            "misc": "{'confidence': 0.9}", "qgis_misc_str": "'{\"primary\": \"cafe\"}'"
        },
        {
            "id": "'uuid-delta'", 
            "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665010)'))", 
            "theme": "'places'", "type": "'place'", 
            "misc": "{'confidence': 0.9}", "qgis_misc_str": "'{\"primary\": \"restaurant\"}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_stack", contract, rows)
    
    processor = Step2Processor(memory_db)
    
    processor.process_feature(
        source_expression="mock_stack", 
        output_table_name="out_dedup", 
        theme="places", 
        feature_type="place", 
        categories_filter=["*"], 
        confidence_threshold=0.0
    )
    
    # 1. Total Compression Validation
    res_total = memory_db.execute("SELECT COUNT(*) FROM out_dedup").fetchone()
    count = res_total[0] if res_total else 0
    assert count == 2, f"[REG-FLT-DEDUP-01] Deduplication Violation: Expected 2 clustered rows, got {count}."
    
    # 2. Master & Siblings Validation
    master_row = memory_db.execute("SELECT id, siblings_ids FROM out_dedup WHERE qgis_misc_str = '{\"primary\": \"cafe\"}'").fetchone()
    assert master_row is not None, "[REG-FLT-DEDUP-01] Master entity missing."
    
    master_id = master_row[0]
    siblings = master_row[1]
    
    assert len(siblings) == 2, f"[REG-FLT-DEDUP-01] Siblings Array Violation: Expected 2 absorbed UUIDs, found {len(siblings)}."
    assert master_id not in siblings, "[REG-FLT-DEDUP-01] Array Logic Violation: Master ID must not be present in the siblings array."
    
    # 3. Isolated Entity Validation
    isolated_row = memory_db.execute("SELECT id, siblings_ids FROM out_dedup WHERE id = 'uuid-delta'").fetchone()
    assert isolated_row is not None, "[REG-FLT-DEDUP-01] Isolated entity incorrectly absorbed."
    assert len(isolated_row[1]) == 0, "[REG-FLT-DEDUP-01] Siblings Array Violation: Isolated entity should have an empty siblings array."