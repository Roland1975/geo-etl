# tests/test_logic_step_3.py
import duckdb
import pytest
import h3
from core.logic_step_3 import Step3Processor

@pytest.fixture
def memory_db():
    # [GLOBAL-ARC-1] Architecture: Base DuckDB In-Memory
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

def create_mock_filtered_master(conn: duckdb.DuckDBPyConnection) -> str:
    # [GLOBAL-TST-01] TDD Architecture: Isolation In-Memory via SQL Mocks
    table_name = "mock_filtered_master"
    
    lat, lng = 50.80, 4.35
    if hasattr(h3, 'latlng_to_cell'): h_str = h3.latlng_to_cell(lat, lng, 11)
    else: h_str = h3.geo_to_h3(lat, lng, 11)
    
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'feat_1' AS id,
            ST_Transform(ST_Multi(ST_GeomFromText('POINT({lng} {lat})')), 'EPSG:4326', 'EPSG:3812') AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res11
    """)
    return table_name

def test_process_clipping(memory_db):
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    
    # [GLOBAL-ARC-10] Enforces strict MULTIPOINT contract internally post-clipping
    processor.process_clipping(source_expression, "out_clipped_res11", resolution=11, expected_geom_type="MULTIPOINT")
    
    # [GLOBAL-TST-02] Encapsulated Verification Logic
    # [REG-H3-SCH-02] Clipped Table Schema strict validation
    assert processor.verify_schema_types("out_clipped_res11", {"clipped_geom": "GEOMETRY", "h3_index": "BIGINT", "id": "VARCHAR"})
    # [REG-H3-CLIP-XX] Spatial clipping 1-N generated a valid intersection and preserved the index
    assert processor.verify_row_count("out_clipped_res11", 1)
    assert processor.verify_valid_h3_index("out_clipped_res11")