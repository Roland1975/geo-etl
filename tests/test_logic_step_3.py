# tests/test_logic_step_3.py
import duckdb
import pytest
import h3
from core.logic_step_3 import Step3Processor

@pytest.fixture
def memory_db():
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

def create_mock_filtered_master(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_filtered_master"
    
    # Let's generate a valid H3 index for Brussels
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

# --- ATOMIC TESTS ---

def test_step3_intersection(memory_db):
    """[REG-H3-CLIP-XX] Verifies that the spatial clipping generated valid row fragments."""
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    
    processor.process_clipping(source_expression, "out_clipped_res11", resolution=11, expected_geom_type="MULTIPOINT")
    
    assert processor.verify_row_count("out_clipped_res11", 1), "Clipping did not generate any fragments."
    assert processor.verify_valid_h3_index("out_clipped_res11"), "Generated fragment has an invalid H3 index."

def test_step3_clipped_schema(memory_db):
    """[REG-H3-SCH-02] Verifies the strict schema structure for the 1-N clipped tables."""
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    
    processor.process_clipping(source_expression, "out_schema_res11", resolution=11, expected_geom_type="MULTIPOINT")
    
    expected_schema = {
        "h3_index": "BIGINT",
        "id": "VARCHAR",
        "clipped_geom": "GEOMETRY"
    }
    assert processor.verify_schema_types("out_schema_res11", expected_schema)