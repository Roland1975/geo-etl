# tests/test_logic_step_1.py
import duckdb
import pytest
from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin

@pytest.fixture
def config_toi():
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Returns a bounding box array corresponding to the Uccle, Brussels Area of Interest.
    """
    # 1. Returns a bounding box array corresponding to the Uccle, Brussels Area of Interest.
    return [4.3400, 50.8080, 4.3750, 50.8180]

@pytest.fixture
def h3_resolutions():
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Returns an array of hierarchical H3 resolutions to compute.
    """
    # 1. Returns an array of hierarchical H3 resolutions to compute.
    return [8, 9, 10, 11]

# --- MOCKS ---
def create_mock_places_for_bbox(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define the table name.
    2. Create a temporary DuckDB table simulating places located inside and outside the defined bounding box.
    3. Return table name string.
    """
    # 1. Define the table name.
    table_name = "mock_places_bbox"
    # 2. Create a temporary DuckDB table simulating places located inside and outside the defined bounding box.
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
    # 3. Return table name string.
    return table_name

def create_mock_transportation_for_densification(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define the table name.
    2. Create a temporary DuckDB table simulating a road network linestring for densification testing.
    3. Return table name string.
    """
    # 1. Define the table name.
    table_name = "mock_transportation_dens"
    # 2. Create a temporary DuckDB table simulating a road network linestring for densification testing.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'trp_1' AS id, ST_GeomFromText('LINESTRING(4.35 50.810, 4.36 50.815)') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.36, 'ymax': 50.815}} AS bbox,
            1 AS version, 'primary' AS "class", 'road' AS subclass, [] AS connectors, [] AS routes,
            [] AS access_restrictions, 'paved' AS road_surface, {{'primary': 'Main Street'}} AS names, [] AS sources
    """)
    # 3. Return table name string.
    return table_name

def create_mock_buildings_for_schema(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define the table name.
    2. Create a temporary DuckDB table simulating a building polygon with rich metadata attributes.
    3. Return table name string.
    """
    # 1. Define the table name.
    table_name = "mock_buildings_schema"
    # 2. Create a temporary DuckDB table simulating a building polygon with rich metadata attributes.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS SELECT
            'bld_1' AS id, ST_GeomFromText('POLYGON((4.35 50.810, 4.35 50.811, 4.351 50.811, 4.351 50.810, 4.35 50.810))') AS geometry,
            {{'xmin': 4.35, 'ymin': 50.810, 'xmax': 4.351, 'ymax': 50.811}} AS bbox,
            1 AS version, 'commercial' AS "class", 'shop' AS subtype, 15.5 AS height, 3 AS num_floors,
            0 AS level, false AS is_underground, false AS has_parts, {{'primary': 'Mock Store'}} AS names, [] AS sources
    """)
    # 3. Return table name string.
    return table_name

def create_mock_base_land_mixed(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define the table name.
    2. Create a temporary DuckDB table simulating a highly heterogeneous schema combining Polygons, Points, and Lines.
    3. Return table name string.
    """
    # 1. Define the table name.
    table_name = "mock_base_land_mixed"
    # 2. Create a temporary DuckDB table simulating a highly heterogeneous schema combining Polygons, Points, and Lines.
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
    # 3. Return table name string.
    return table_name

# --- ATOMIC TESTS ---
def test_step1_bbox_filter(memory_db, config_toi, h3_resolutions):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate that the native bounding box pre-filter correctly eliminates features strictly outside the defined Area of Interest.
    * Test Data Rationale: Utilizes two mock places: one located precisely inside the TOI and one located outside (e.g., Paris).
    * Tested Rules: [REG-GEN-GEO-01].
    * Expected Outcome: The feature intersecting the TOI is preserved while the external feature is immediately discarded.
    * Example: A cafe in Brussels survives the initial SQL filtering clause `WHERE bbox.xmin >= 4.3400...`.
    """
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_places_for_bbox(memory_db), "out_bbox_places", "places", "place")
    res_in = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_in'").fetchone()[0]
    res_out = memory_db.execute("SELECT count(*) FROM out_bbox_places WHERE id = 'plc_out'").fetchone()[0]
    
    assert res_in == 1, "[REG-GEN-GEO-01] Spatial Filter Violation: Feature inside BBOX was incorrectly eliminated."
    assert res_out == 0, "[REG-GEN-GEO-01] Spatial Filter Violation: Feature outside BBOX was not eliminated."

def test_step1_densification(memory_db, config_toi, h3_resolutions):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate that linear geometries are successfully densified into multiple vertices to generate comprehensive H3 indices mapping.
    * Test Data Rationale: Employs a linear spatial segment simulating a road stretch requiring metric interpolation.
    * Tested Rules: [REG-H3-POLY-02], [REG-H3-POLY-XX].
    * Expected Outcome: The generated `h3_res11` column for the road segment must contain multiple unique H3 identifiers reflecting its trajectory.
    * Example: A 100m segmentized road yields an array of H3 cells like `[12345, 12346, 12347]`.
    """
    processor = Step1Processor(memory_db, config_toi, h3_resolutions, segmentize_step_m=5.0)
    processor.process_feature(create_mock_transportation_for_densification(memory_db), "out_transportation", "transportation", "segment")
    
    assert processor.verify_densification_success("out_transportation", "h3_res11"), "[REG-H3-POLY-XX] H3 Polyfill Violation: Complex geometries must yield > 1 H3 cell index."

def test_step1_master_schema(memory_db, config_toi, h3_resolutions):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Verify that the processed output strictly conforms to the expected master table geometric and architectural schema structure.
    * Test Data Rationale: A mock building polygon encompassing complex standard Overture properties.
    * Tested Rules: [REG-H3-SCH-01].
    * Expected Outcome: The target table must structurally possess the required data types natively parsed by DuckDB.
    * Example: Ensures `misc` is parsed as `STRUCT` and `h3_res11` as an array of `BIGINT`.
    """
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_buildings_for_schema(memory_db), "out_buildings", "buildings", "building")
    expected_schema = {"geometry": "GEOMETRY", "misc": "STRUCT", "h3_res11": "BIGINT[]"}
    
    assert processor.verify_schema_types("out_buildings", expected_schema), "[REG-H3-SCH-01] Schema Violation: Master Table schema data types mismatch."

def test_step1_mixed_geometry_contract(memory_db, config_toi, h3_resolutions):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Ensure that processing schemas known to output mixed geometry types does not inadvertently drop valid spatial entries.
    * Test Data Rationale: Applies a mock base_land table containing heterogeneous geometries (a forest polygon, a peak point, and a cliff linestring).
    * Tested Rules: [GLOBAL-ARC-10].
    * Expected Outcome: All 3 input geometries must survive initial spatial casting and exist in the final output block.
    * Example: A combination of `Point`, `Polygon`, and `LineString` successfully aggregates into a unified `GEOMETRY` column layout.
    """
    processor = Step1Processor(memory_db, config_toi, h3_resolutions)
    processor.process_feature(create_mock_base_land_mixed(memory_db), "out_base_land_mixed", "base", "land")
    
    assert processor.verify_row_count("out_base_land_mixed", 3), "[GLOBAL-ARC-10] Geometric Contract Violation: Mixed geometries were incorrectly dropped."

# --- MIXIN CONTRACT TESTS ---
class TestStep1Contracts(GeometryContractMixin, MultithreadContractMixin):
    def get_processor(self, memory_db):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Initialize and return a Step1Processor instance tailored for Mixin contract testing.
        """
        # 1. Initialize and return a Step1Processor instance tailored for Mixin contract testing.
        return Step1Processor(memory_db, [0,0,0,0], [8], 5.0)

    def get_multithread_tasks(self):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Return an array of execution tasks associating a theme, type, and mock construction function to simulate concurrent workloads.
        """
        # 1. Return an array of execution tasks associating a theme, type, and mock construction function to simulate concurrent workloads.
        return [
            ("places", "place", create_mock_places_for_bbox),
            ("transportation", "segment", create_mock_transportation_for_densification),
            ("buildings", "building", create_mock_buildings_for_schema)
        ]

    def execute_multithread_worker(self, config, task):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Extract context variables from task wrapper.
        2. Establish isolated memory thread connection.
        3. Trigger specific schema processing workload.
        4. Measure processed row count.
        5. Terminate thread connection and return results.
        """
        # 1. Extract context variables from task wrapper.
        theme, feature_type, mock_func = task
        # 2. Establish isolated memory thread connection.
        conn = get_duckdb_connection(config, context_id=f"test1_{theme}")
        source_table = mock_func(conn)
        processor = Step1Processor(conn, [4.3400, 50.8080, 4.3750, 50.8180], [8, 9, 10, 11])
        # 3. Trigger specific schema processing workload.
        processor.process_feature(source_table, f"out_{theme}", theme, feature_type)
        # 4. Measure processed row count.
        res = conn.execute(f"SELECT COUNT(*) FROM out_{theme}").fetchone()[0]
        # 5. Terminate thread connection and return results.
        conn.close()
        return res