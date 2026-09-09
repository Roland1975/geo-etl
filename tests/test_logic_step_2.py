# tests/test_logic_step_2.py
import duckdb
import pytest
from core.logic_step_2 import Step2Processor

@pytest.fixture
def memory_db():
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

def create_mock_master_places(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_places"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        -- 1. Valid Point
        SELECT 'plc_valid' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.85, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        -- 2. Invalid Point (Low Confidence)
        SELECT 'plc_low_conf' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.40, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        -- 3. Invalid Point (Wrong Semantic Category)
        SELECT 'plc_wrong_cat' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.90, 'categories': {{'primary': 'car_repair'}}}} AS misc, [123456789] AS h3_res11
    """)
    return table_name

def test_process_places_filters(memory_db):
    processor = Step2Processor(memory_db)
    processor.process_places(create_mock_master_places(memory_db), "out_filtered_places", categories_filter=["restaurant", "cafe"], confidence_threshold=0.70)
    
    assert processor.verify_row_count("out_filtered_places", 1)
    assert processor.verify_survival("out_filtered_places", "plc_valid")
    assert processor.verify_elimination("out_filtered_places", "plc_wrong_cat")

def create_mock_master_buildings(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_buildings"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        -- 1. Valid Building
        SELECT 'bld_valid' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        -- 2. Invalid Building (Too Small)
        SELECT 'bld_tiny' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        -- 3. Invalid Building (Wrong Semantic Category)
        SELECT 'bld_ruin' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'ruin'}} AS misc, [123] AS h3_res11
    """)
    return table_name

def test_process_buildings_filters(memory_db):
    processor = Step2Processor(memory_db)
    processor.process_buildings(create_mock_master_buildings(memory_db), "out_filtered_buildings", categories_filter=["residential", "commercial"])
    
    assert processor.verify_row_count("out_filtered_buildings", 1)
    assert processor.verify_survival("out_filtered_buildings", "bld_valid")
    assert processor.verify_elimination("out_filtered_buildings", "bld_ruin")

def create_mock_master_transportation(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_transportation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        -- 1. Valid Road
        SELECT 'trp_valid' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'primary'}} AS misc, [123] AS h3_res11
        UNION ALL
        -- 2. Invalid Road (Wrong Semantic Category - Track)
        SELECT 'trp_track' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'track'}} AS misc, [123] AS h3_res11
    """)
    return table_name

def test_process_transportation_filters(memory_db):
    processor = Step2Processor(memory_db)
    processor.process_transportation(create_mock_master_transportation(memory_db), "out_filtered_transportation", categories_filter=["motorway", "primary", "residential"])
    
    assert processor.verify_row_count("out_filtered_transportation", 1)
    assert processor.verify_survival("out_filtered_transportation", "trp_valid")
    assert processor.verify_elimination("out_filtered_transportation", "trp_track")