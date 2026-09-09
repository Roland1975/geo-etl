# tests/test_logic_step_1.py
import duckdb
import pytest
from core.logic_step_1 import Step1Processor

@pytest.fixture
def memory_db():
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

# --- MOCKS ---

def create_mock_places_for_bbox(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_places_bbox"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        -- 1. Valid Place (Inside Uccle BBOX: Lon 4.35, Lat 50.81)
        SELECT 'plc_in' AS id, ST_GeomFromText('POINT(4.35 50.81)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.35, 'ymax': 50.81}} AS bbox,
            1 AS version, 0.9 AS confidence, {{'primary': 'cafe'}} AS categories,
            'Brand' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials, {{'primary': 'In Cafe'}} AS names, [] AS sources
        UNION ALL
        -- 2. Invalid Place (Outside BBOX - Paris: Lon 2.35, Lat 48.85)
        SELECT 'plc_out' AS id, ST_GeomFromText('POINT(2.35 48.85)') AS geometry,
            {{'xmin': 2.35, 'ymin': 48.85, 'xmax': 2.35, 'ymax': 48.85}} AS bbox,
            1 AS version, 0.9 AS confidence, {{'primary': 'cafe'}} AS categories,
            'Brand' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials, {{'primary': 'Out Cafe'}} AS names, [] AS sources
    """)
    return table_name

def create_mock_transportation_for_densification(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_transportation_dens"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'trp_1' AS id, ST_GeomFromText('LINESTRING(4.35 50.810, 4.36 50.815)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.36, 'ymax': 50.815}} AS bbox,
            1 AS version, 'primary' AS "class", 'road' AS subclass, [] AS connectors, [] AS routes,
            [] AS access_restrictions, 'paved' AS road_surface, {{'primary': 'Main Street'}} AS names, [] AS sources
    """)
    return table_name

def create_mock_buildings_for_schema(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_buildings_schema"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'bld_1' AS id, ST_GeomFromText('POLYGON((4.35 50.810, 4.35 50.811, 4.351 50.811, 4.351 50.810, 4.35 50.810))') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.351, 'ymax': 50.811}} AS bbox,
            1 AS version, 'commercial' AS "class", 'shop' AS subtype, 15.5 AS height, 3 AS num_floors,
            0 AS level, false AS is_underground, false AS has_parts, {{'primary': 'Mock Store'}} AS names, [] AS sources
    """)
    return table_name

# --- ATOMIC TESTS ---

def test_step1_bbox_filter(memory_db, config_toi, h3_resolutions):
    """[REG-GEN-GEO-01] Checks that features outside the BBOX are strictly dropped."""
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_places(create_mock_places_for_bbox(memory_db), "out_bbox_places")
    
    # We use basic SQL here just for the test assertion logic to isolate IDs
    res_in = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_in'").fetchone()[0]
    res_out = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_out'").fetchone()[0]
    
    assert res_in == 1, "Feature inside BBOX was incorrectly eliminated."
    assert res_out == 0, "Feature outside BBOX was not eliminated."

def test_step1_densification(memory_db, config_toi, h3_resolutions):
    """[REG-H3-POLY-XX] Validates that metric densification generated multiple distinct H3 cells."""
    processor = Step1Processor(memory_db, config_toi, h3_resolutions, segmentize_step_m=5.0)
    processor.process_transportation(create_mock_transportation_for_densification(memory_db), "out_transportation")
    
    assert processor.verify_densification_success("out_transportation", "h3_res11")

def test_step1_master_schema(memory_db, config_toi, h3_resolutions):
    """[REG-H3-SCH-01] Validates the strict column schema of the exported Master Table."""
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_buildings(create_mock_buildings_for_schema(memory_db), "out_buildings")
    
    # Ensures geometry, struct misc, and H3 array are correctly formatted
    expected_schema = {
        "geometry": "GEOMETRY",
        "misc": "STRUCT",
        "h3_res11": "BIGINT[]"
    }
    assert processor.verify_schema_types("out_buildings", expected_schema)