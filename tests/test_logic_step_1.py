# tests/test_logic_step_1.py
# VERSION ID: TS131
import duckdb
import pytest
from typing import List, Any, Dict
from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin

@pytest.fixture
def config_toi() -> List[float]:
    return [4.3400, 50.8080, 4.3750, 50.8180]

@pytest.fixture
def h3_resolutions() -> List[int]:
    return [8, 9, 10]

# --- MOCKS ---
def create_mock_places_for_bbox(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_places_bbox"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'plc_in' AS id, ST_GeomFromText('POINT(4.35 50.81)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.35, 'ymax': 50.81}} AS bbox,
            1 AS version, 0.9 AS confidence, {{'primary': 'cafe'}} AS categories,
            'Brand' AS brand, [] AS addresses, [] AS phones, [] AS websites,
            [] AS emails, [] AS socials, {{'primary': 'In Cafe'}} AS names, [] AS sources
        UNION ALL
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

def create_mock_base_land_mixed(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_base_land_mixed"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'land_forest' AS id, ST_GeomFromText('POLYGON((4.35 50.810, 4.35 50.811, 4.351 50.811, 4.351 50.810, 4.35 50.810))') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.351, 'ymax': 50.811}} AS bbox,
            1 AS version, 'land' AS subtype, 'forest' AS "class"
        UNION ALL
        SELECT 'land_peak' AS id, ST_GeomFromText('POINT(4.355 50.815)') AS geometry,
            {{'xmin': 4.355, 'ymin': 50.815, 'xmax': 4.355, 'ymax': 50.815}} AS bbox,
            1 AS version, 'physical' AS subtype, 'peak' AS "class"
        UNION ALL
        SELECT 'land_cliff' AS id, ST_GeomFromText('LINESTRING(4.35 50.81, 4.36 50.815)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.36, 'ymax': 50.815}} AS bbox,
            1 AS version, 'physical' AS subtype, 'cliff' AS "class"
    """)
    return table_name

# --- ATOMIC TESTS ---
def test_step1_bbox_filter(memory_db: duckdb.DuckDBPyConnection, config_toi: List[float], h3_resolutions: List[int]) -> None:
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_places_for_bbox(memory_db), "out_bbox_places", "places", "place")
    
    res_in = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_in'").fetchone()
    count_in = res_in[0] if res_in else 0
    res_out = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_out'").fetchone()
    count_out = res_out[0] if res_out else 0
    
    assert count_in == 1, "[REG-GEN-GEO-01] Spatial Filter Violation: Feature inside BBOX was incorrectly eliminated."
    assert count_out == 0, "[REG-GEN-GEO-01] Spatial Filter Violation: Feature outside BBOX was not eliminated."

def test_step1_densification(memory_db: duckdb.DuckDBPyConnection, config_toi: List[float], h3_resolutions: List[int]) -> None:
    processor = Step1Processor(memory_db, config_toi, h3_resolutions, segmentize_step_m=5.0)
    processor.process_feature(create_mock_transportation_for_densification(memory_db), "out_transportation", "transportation", "segment")
    
    assert processor.verify_densification_success("out_transportation", "h3_res10"), "[REG-H3-POLY-XX] H3 Polyfill Violation: Complex geometries must yield > 1 H3 cell index."

def test_step1_master_schema(memory_db: duckdb.DuckDBPyConnection, config_toi: List[float], h3_resolutions: List[int]) -> None:
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_buildings_for_schema(memory_db), "out_buildings", "buildings", "building")
    expected_schema = {"geometry": "GEOMETRY", "misc": "STRUCT", "h3_res10": "BIGINT[]"}
    
    assert processor.verify_schema_types("out_buildings", expected_schema), "[REG-H3-SCH-01] Schema Violation: Master Table schema data types mismatch."

def test_step1_mixed_geometry_contract(memory_db: duckdb.DuckDBPyConnection, config_toi: List[float], h3_resolutions: List[int]) -> None:
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_base_land_mixed(memory_db), "out_base_land_mixed", "base", "land")
    
    assert processor.verify_row_count("out_base_land_mixed", 3), "[GLOBAL-ARC-10] Geometric Contract Violation: Mixed geometries were incorrectly dropped."

# --- MIXIN CONTRACT TESTS ---
class TestStep1Contracts(GeometryContractMixin, MultithreadContractMixin):
    def get_processor(self, memory_db: duckdb.DuckDBPyConnection) -> Step1Processor:
        return Step1Processor(memory_db, [0.0, 0.0, 0.0, 0.0], [8], 5.0)

    def get_multithread_tasks(self) -> List[Any]:
        return [
            ("places", "place", create_mock_places_for_bbox),
            ("transportation", "segment", create_mock_transportation_for_densification),
            ("buildings", "building", create_mock_buildings_for_schema)
        ]

    def execute_multithread_worker(self, config: Dict[str, Any], task: Any) -> int:
        theme, feature_type, mock_func = task
        conn = get_duckdb_connection(config, context_id=f"test1_{theme}")
        source_table = mock_func(conn)
        processor = Step1Processor(conn, [4.3400, 50.8080, 4.3750, 50.8180], [8, 9, 10])
        processor.process_feature(source_table, f"out_{theme}", theme, feature_type)
        
        res = conn.execute(f"SELECT COUNT(*) FROM out_{theme}").fetchone()
        count = res[0] if res else 0
        conn.close()
        return int(count)