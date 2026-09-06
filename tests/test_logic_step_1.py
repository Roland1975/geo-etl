# tests/test_logic_step_1.py
import duckdb
import pytest
import os
from core.logic_step_1 import Step1Processor
from config.settings import CONFIG

# [GLOBAL-ARC-5] TDD isolated execution
@pytest.fixture
def memory_db():
    """
    [GLOBAL-DOC-1] Initializes an in-memory DuckDB database for testing.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

@pytest.fixture
def config_toi():
    """
    [GLOBAL-DOC-1] Extracts and returns the global TOI configuration list for tests.
    """
    # [GLOBAL-DEF-TOI] Extracted from the global dotted key
    return CONFIG['global.toi']

def create_mock_buildings_table(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-1] Generates a dummy table simulating Overture Maps Building schema.
    """
    table_name = "mock_buildings"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'bld_1' AS id,
            ST_GeomFromText('POLYGON((4.35 50.80, 4.35 50.801, 4.351 50.801, 4.351 50.80, 4.35 50.80))') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.80, 'xmax': 4.351, 'ymax': 50.801}} AS bbox,
            1 AS version,
            0.85 AS confidence,
            'commercial' AS "class",
            'shop' AS subtype,
            15.5 AS height,
            3 AS num_floors,
            0 AS level,
            false AS is_underground,
            false AS has_parts,
            {{'primary': 'Mock Store', 'common': map(['en'], ['Mock Store']), 'rules': []}} AS names,
            [] AS sources
    """)
    return table_name

def test_process_buildings(memory_db, config_toi):
    source_expression = create_mock_buildings_table(memory_db)
    processor = Step1Processor(memory_db, config_toi)
    
    # Execute with default confidence 0.70
    processor.process_buildings(source_expression, "out_buildings", confidence_threshold=0.70)
    
    result = memory_db.execute("SELECT id, theme, type, version, typeof(geometry), typeof(misc) FROM out_buildings").fetchall()
    assert len(result) == 1, "The spatial filter or area filter excluded the valid mock polygon."
    
    row = result[0]
    assert row[0] == 'bld_1'
    assert row[1] == 'buildings'
    assert row[2] == 'building'
    assert 'MULTIPOLYGON' in row[4].upper() or 'GEOMETRY' in row[4].upper()
    assert 'STRUCT' in row[5].upper()
    
    area = memory_db.execute("SELECT ST_Area(geometry) FROM out_buildings").fetchone()[0]
    assert area >= 20.0

def create_mock_places_table(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-1] Generates dummy places, including one with low confidence to test REG-GEN-QUAL-01.
    """
    table_name = "mock_places"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        -- Valid row (high confidence)
        SELECT
            'plc_1' AS id,
            ST_GeomFromText('POINT(4.35 50.80)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.80, 'xmax': 4.35, 'ymax': 50.80}} AS bbox,
            1 AS version,
            0.85 AS confidence,
            {{'primary': 'restaurant', 'alternate': []}} AS categories,
            'Mock Brand' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials,
            {{'primary': 'Mock Resto', 'common': map(['en'], ['Mock Resto']), 'rules': []}} AS names,
            [] AS sources
        UNION ALL
        -- Invalid row (low confidence) - should be filtered out!
        SELECT
            'plc_2_low_conf' AS id,
            ST_GeomFromText('POINT(4.35 50.80)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.80, 'xmax': 4.35, 'ymax': 50.80}} AS bbox,
            1 AS version,
            0.40 AS confidence,
            {{'primary': 'restaurant', 'alternate': []}} AS categories,
            'Bad Resto' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials,
            {{'primary': 'Bad Resto', 'common': map(['en'], ['Bad Resto']), 'rules': []}} AS names,
            [] AS sources
    """)
    return table_name

def test_process_places(memory_db, config_toi):
    source_expression = create_mock_places_table(memory_db)
    processor = Step1Processor(memory_db, config_toi)
    categories_filter = ["restaurant", "cafe"]
    
    # Execute with confidence threshold 0.70
    processor.process_places(source_expression, "out_places", categories_filter, confidence_threshold=0.70)
    
    result = memory_db.execute("SELECT id, theme, type, typeof(misc) FROM out_places").fetchall()
    
    # [REG-GEN-QUAL-01] Validation: We inserted 2 rows, but only 1 should survive the 0.70 threshold.
    assert len(result) == 1, "The confidence filter failed to remove the low confidence POI."
    assert result[0][0] == 'plc_1', "The wrong POI was kept."
    assert result[0][1] == 'places'

def create_mock_transportation_table(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-1] Generates a dummy table simulating Overture Maps Transportation (segments) schema.
    """
    table_name = "mock_transportation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'trp_1' AS id,
            ST_GeomFromText('LINESTRING(4.35 50.80, 4.36 50.81)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.80, 'xmax': 4.36, 'ymax': 50.81}} AS bbox,
            1 AS version,
            0.90 AS confidence,
            'primary' AS "class",
            'road' AS subclass,
            [] AS connectors,
            [] AS routes,
            [] AS access_restrictions,
            0 AS level,
            'paved' AS surface,
            [] AS flags,
            {{'primary': 'Main Street', 'common': map(['en'], ['Main Street']), 'rules': []}} AS names,
            [] AS sources
    """)
    return table_name

def test_process_transportation(memory_db, config_toi):
    """
    [GLOBAL-DOC-1] Tests the semantic filtering logic for transportation lines (REG-TRP-SEM-01).
    """
    source_expression = create_mock_transportation_table(memory_db)
    processor = Step1Processor(memory_db, config_toi)
    
    # Filter looking specifically for 'primary' roads
    categories_filter = ["primary", "motorway"]
    
    processor.process_transportation(source_expression, "out_transportation", categories_filter, confidence_threshold=0.70)
    
    result = memory_db.execute("SELECT id, theme, type, typeof(misc) FROM out_transportation").fetchall()
    
    assert len(result) == 1, "The spatial or semantic filter excluded the valid mock road segment."
    assert result[0][0] == 'trp_1'
    assert result[0][1] == 'transportation'
    assert result[0][2] == 'segment'
    assert 'STRUCT' in result[0][3].upper()