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
        SELECT 'plc_valid' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.85, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        SELECT 'plc_low_conf' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.40, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        SELECT 'plc_wrong_cat' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.90, 'categories': {{'primary': 'car_repair'}}}} AS misc, [123456789] AS h3_res11
    """)
    return table_name

# --- NOUVEAUX TESTS SCINDÉS POUR PLACES ---

def test_places_confidence_filter(memory_db):
    """Vérifie UNIQUEMENT le rejet des points d'intérêt sous le seuil de confiance."""
    processor = Step2Processor(memory_db)
    # On désactive le filtre sémantique avec ["*"]
    processor.process_places(create_mock_master_places(memory_db), "out_conf", categories_filter=["*"], confidence_threshold=0.70)
    
    assert processor.verify_survival("out_conf", "plc_valid")
    assert processor.verify_elimination("out_conf", "plc_low_conf") # Rejeté pour confiance
    assert processor.verify_survival("out_conf", "plc_wrong_cat")   # Survit car filtre sémantique désactivé

def test_places_semantic_filter(memory_db):
    """Vérifie UNIQUEMENT le rejet des catégories non autorisées."""
    processor = Step2Processor(memory_db)
    # On abaisse la confiance à 0.0 pour isoler le test sémantique
    processor.process_places(create_mock_master_places(memory_db), "out_sem", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert processor.verify_survival("out_sem", "plc_valid")
    assert processor.verify_survival("out_sem", "plc_low_conf")     # Survit car confiance abaissée
    assert processor.verify_elimination("out_sem", "plc_wrong_cat") # Rejeté pour mauvaise catégorie

# ------------------------------------------

def create_mock_master_buildings(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_buildings"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'bld_valid' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'bld_tiny' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'bld_ruin' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'ruin'}} AS misc, [123] AS h3_res11
    """)
    return table_name

# --- NOUVEAUX TESTS SCINDÉS POUR BUILDINGS ---

def test_buildings_area_filter(memory_db):
    """Vérifie UNIQUEMENT le rejet des micro-polygones (< 20m²)."""
    processor = Step2Processor(memory_db)
    processor.process_buildings(create_mock_master_buildings(memory_db), "out_area", categories_filter=["*"])
    
    assert processor.verify_survival("out_area", "bld_valid")
    assert processor.verify_elimination("out_area", "bld_tiny") # Rejeté car trop petit (< 20m²)
    assert processor.verify_survival("out_area", "bld_ruin")    # Survit car filtre sémantique désactivé

def test_buildings_semantic_filter(memory_db):
    """Vérifie UNIQUEMENT le rejet des bâtiments non désirés."""
    processor = Step2Processor(memory_db)
    processor.process_buildings(create_mock_master_buildings(memory_db), "out_sem_bld", categories_filter=["residential"])
    
    assert processor.verify_survival("out_sem_bld", "bld_valid")
    assert processor.verify_elimination("out_sem_bld", "bld_ruin") # Rejeté pour mauvaise classe

# ---------------------------------------------
# Le test de transport n'ayant qu'un seul comportement (sémantique), il peut rester unitaire.

def create_mock_master_transportation(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_transportation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'trp_valid' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'primary'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'trp_track' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'track'}} AS misc, [123] AS h3_res11
    """)
    return table_name

def test_transportation_semantic_filter(memory_db):
    processor = Step2Processor(memory_db)
    processor.process_transportation(create_mock_master_transportation(memory_db), "out_filtered_transportation", categories_filter=["motorway", "primary", "residential"])
    
    assert processor.verify_survival("out_filtered_transportation", "trp_valid")
    assert processor.verify_elimination("out_filtered_transportation", "trp_track")