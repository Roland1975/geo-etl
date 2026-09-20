# tests/test_logic_step_2.py
# VERSION ID: TS231
import duckdb
import pytest
from typing import List, Any, Dict
from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin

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

def create_mock_master_transportation(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_master_transportation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'trp_valid' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'primary'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'trp_track' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'track'}} AS misc, [123] AS h3_res11
    """)
    return table_name

def create_mock_missing_struct_key(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_missing_struct_key"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'feat_1' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'base' AS theme, 'land_use' AS type, 1 AS version, {{'sources': 'osm'}} AS misc, [123] AS h3_res11
    """)
    return table_name

# --- ATOMIC TESTS ---
def test_places_confidence_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_places(memory_db), "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.70)
    
    assert processor.verify_survival("out_conf", "plc_valid"), "[REG-PLC-QUAL-01] Confidence Filter Violation."
    assert processor.verify_elimination("out_conf", "plc_low_conf"), "[REG-PLC-QUAL-01] Confidence Filter Violation."
    assert processor.verify_survival("out_conf", "plc_wrong_cat"), "[REG-PLC-QUAL-01] Confidence Filter Violation."

def test_places_semantic_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_places(memory_db), "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert processor.verify_survival("out_sem", "plc_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation."
    assert processor.verify_survival("out_sem", "plc_low_conf"), "[REG-FLT-SEM-01] Semantic Filter Violation."
    assert processor.verify_elimination("out_sem", "plc_wrong_cat"), "[REG-FLT-SEM-01] Semantic Filter Violation."

def test_buildings_area_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_buildings(memory_db), "out_area", "buildings", "building", categories_filter=["*"])
    
    assert processor.verify_survival("out_area", "bld_valid"), "[REG-FLT-GEO-01] Spatial Filter Violation."
    assert processor.verify_elimination("out_area", "bld_tiny"), "[REG-FLT-GEO-01] Spatial Filter Violation."
    assert processor.verify_survival("out_area", "bld_ruin"), "[REG-FLT-GEO-01] Spatial Filter Violation."

def test_buildings_semantic_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_buildings(memory_db), "out_sem_bld", "buildings", "building", categories_filter=["residential"])
    
    assert processor.verify_survival("out_sem_bld", "bld_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation."
    assert processor.verify_elimination("out_sem_bld", "bld_ruin"), "[REG-FLT-SEM-01] Semantic Filter Violation."

def test_transportation_semantic_filter(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_transportation(memory_db), "out_filtered_transportation", "transportation", "segment", categories_filter=["motorway", "primary", "residential"])
    
    assert processor.verify_survival("out_filtered_transportation", "trp_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation."
    assert processor.verify_elimination("out_filtered_transportation", "trp_track"), "[REG-FLT-SEM-01] Semantic Filter Violation."

def test_missing_struct_key_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_missing_struct_key(memory_db), "out_resilient", "base", "land_use", categories_filter=["residential"])
    
    assert processor.verify_row_count("out_resilient", 0), "[GLOBAL-ARC-15] Semantic Introspection Violation."

# --- MIXIN CONTRACT TESTS ---
class TestStep2Contracts(GeometryContractMixin, MultithreadContractMixin):
    def get_processor(self, memory_db: duckdb.DuckDBPyConnection) -> Step2Processor:
        return Step2Processor(memory_db)

    def get_multithread_tasks(self) -> List[Any]:
        return [
            ("places", "place", create_mock_master_places, ["*"]),
            ("buildings", "building", create_mock_master_buildings, ["residential"]),
            ("transportation", "segment", create_mock_master_transportation, ["primary"])
        ]

    def execute_multithread_worker(self, config: Dict[str, Any], task: Any) -> int:
        theme, feature_type, mock_func, cat_filter = task
        conn = get_duckdb_connection(config, context_id=f"test2_{theme}")
        source_table = mock_func(conn)
        processor = Step2Processor(conn)
        processor.process_feature(source_table, f"out_{theme}", theme, feature_type, categories_filter=cat_filter, confidence_threshold=0.7)
        
        res = conn.execute(f"SELECT COUNT(*) FROM out_{theme}").fetchone()
        count = res[0] if res else 0
        
        conn.close()
        return int(count)