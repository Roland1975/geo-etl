# tests/test_logic_step_1.py
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

@pytest.fixture
def memory_db():
    # [GLOBAL-ARC-1] Architecture: Base DuckDB In-Memory for maximal performance
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

@pytest.fixture
def config_toi():
    # [GLOBAL-DEF-TOI] Dynamic Bounding Box targeting Uccle Churchill
    return [4.3400, 50.8080, 4.3750, 50.8180]

@pytest.fixture
def h3_resolutions():
    # [REG-H3-RES-01] Dynamic array of H3 resolutions to process
    return [8, 9, 10, 11]

def create_mock_buildings_table(conn: duckdb.DuckDBPyConnection) -> str:
    # [GLOBAL-TST-01] TDD Architecture: Isolation In-Memory via SQL Mocks (No physical Parquet files)
    table_name = "mock_buildings"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'bld_1' AS id,
            ST_GeomFromText('POLYGON((4.35 50.810, 4.35 50.811, 4.351 50.811, 4.351 50.810, 4.35 50.810))') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.351, 'ymax': 50.811}} AS bbox,
            1 AS version, 'commercial' AS "class", 'shop' AS subtype, 15.5 AS height, 3 AS num_floors,
            0 AS level, false AS is_underground, false AS has_parts, {{'primary': 'Mock Store'}} AS names, [] AS sources
    """)
    return table_name

def test_process_buildings(memory_db, config_toi, h3_resolutions):
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    # [GLOBAL-ARC-10] Enforces strict MULTIPOLYGON contract internally during processing
    processor.process_buildings(create_mock_buildings_table(memory_db), "out_buildings")
    
    # [GLOBAL-TST-02] Encapsulated Verification Logic: No SQL logic inside the test script
    # [REG-GEN-GEO-01] Spatial Pre-filtering: Verifies the mock survived the BBOX clip
    assert processor.verify_row_count("out_buildings", 1)
    # [REG-H3-SCH-01] Master Table Schema strict validation
    assert processor.verify_schema_types("out_buildings", {"geometry": "GEOMETRY", "misc": "STRUCT", "h3_res11": "BIGINT[]"})

def create_mock_transportation_table(conn: duckdb.DuckDBPyConnection) -> str:
    # [GLOBAL-TST-01] TDD Architecture: Isolation In-Memory via SQL Mocks
    table_name = "mock_transportation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'trp_1' AS id,
            ST_GeomFromText('LINESTRING(4.35 50.810, 4.36 50.815)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.36, 'ymax': 50.815}} AS bbox,
            1 AS version, 'primary' AS "class", 'road' AS subclass, [] AS connectors, [] AS routes,
            [] AS access_restrictions, 'paved' AS road_surface, {{'primary': 'Main Street'}} AS names, [] AS sources
    """)
    return table_name

def test_process_transportation(memory_db, config_toi, h3_resolutions):
    processor = Step1Processor(memory_db, config_toi, h3_resolutions, segmentize_step_m=5.0)
    # [GLOBAL-ARC-10] Enforces strict MULTILINESTRING contract internally
    processor.process_transportation(create_mock_transportation_table(memory_db), "out_transportation")
    
    # [GLOBAL-TST-02] Encapsulated Verification Logic
    assert processor.verify_row_count("out_transportation", 1)
    # [REG-H3-POLY-XX] Line Polyfill: Validates that metric densification generated multiple distinct H3 cells
    assert processor.verify_densification_success("out_transportation", "h3_res11")

def create_mock_places_table(conn: duckdb.DuckDBPyConnection) -> str:
    # [GLOBAL-TST-01] TDD Architecture: Isolation In-Memory via SQL Mocks
    table_name = "mock_places"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'plc_1' AS id,
            ST_GeomFromText('POINT(4.35 50.810)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.35, 'ymax': 50.810}} AS bbox,
            1 AS version, 0.85 AS confidence, {{'primary': 'restaurant'}} AS categories,
            'Mock Brand' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials, {{'primary': 'Mock Resto'}} AS names, [] AS sources
    """)
    return table_name

def test_process_places(memory_db, config_toi, h3_resolutions):
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    # [GLOBAL-ARC-10] Enforces strict MULTIPOINT contract internally
    processor.process_places(create_mock_places_table(memory_db), "out_places")
    
    # [GLOBAL-TST-02] Encapsulated Verification Logic
    assert processor.verify_row_count("out_places", 1)