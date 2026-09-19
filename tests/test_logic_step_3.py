# tests/test_logic_step_3.py
# VERSION ID: H3C9X
import duckdb
import pytest
import h3
import concurrent.futures
from core.logic_step_3 import Step3Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin

def create_mock_filtered_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Resolve integer index for a predefined spatial coordinate.
    2. Build a duckdb table simulating a semantic-filtered POI with resolution arrays.
    3. Return name of generated temporary table.
    """
    table_name = "mock_filtered_master"
    lat, lng = 50.80, 4.35
    if hasattr(h3, 'latlng_to_cell'): h_str = h3.latlng_to_cell(lat, lng, 10)
    else: h_str = h3.geo_to_h3(lat, lng, 10)
    
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'feat_1' AS id,
            ST_Transform(ST_Multi(ST_GeomFromText('POINT({lng} {lat})')), 'OGC:CRS84', 'EPSG:3812') AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res10,
            [{int(h_str, 16)}::BIGINT] AS h3_res9,
            [{int(h_str, 16)}::BIGINT] AS h3_res8
    """)
    return table_name

def create_mock_blob_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-ARC-13] Simulates a GeoParquet read missing metadata where geometry is a BLOB.
    """
    table_name = "mock_blob_master"
    lat, lng = 50.80, 4.35
    if hasattr(h3, 'latlng_to_cell'): h_str = h3.latlng_to_cell(lat, lng, 10)
    else: h_str = h3.geo_to_h3(lat, lng, 10)
    
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'blob_feat_1' AS id,
            ST_AsWKB(ST_Transform(ST_GeomFromText('POINT({lng} {lat})'), 'OGC:CRS84', 'EPSG:3812')) AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res10
    """)
    return table_name

def create_mock_empty_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-ARC-14] Simulates an Empty State.
    """
    table_name = "mock_empty_master"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} (
            id VARCHAR, geometry GEOMETRY, h3_res10 BIGINT[], h3_res9 BIGINT[], h3_res8 BIGINT[]
        )
    """)
    return table_name

def create_mock_debris_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [REG-GEO-PRN-01] Simulates geometries overlapping slightly with an H3 boundary, creating micro-debris.
    """
    table_name = "mock_debris_master"
    # Using H3 cell 8a186411516ffff (near Uccle)
    h_str = "8a186411516ffff"
    
    # We create a 0.5m x 0.5m tiny polygon inside the cell (area = 0.25 m2)
    # And a 0.05m line inside the cell (length = 0.05 m)
    # Both should be dropped by default pruning thresholds
    
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'micro_poly' AS id,
            ST_Multi(ST_GeomFromText('POLYGON((648000 666000, 648000.5 666000, 648000.5 666000.5, 648000 666000.5, 648000 666000))')) AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res10
        UNION ALL
        SELECT
            'micro_line' AS id,
            ST_Multi(ST_GeomFromText('LINESTRING(648000 666000, 648000.05 666000)')) AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res10
    """)
    return table_name

# --- ATOMIC TESTS ---
def test_step3_intersection(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate the surgical ST_Intersection cutting geometries against dynamically generated H3 boundaries.
    * Test Data Rationale: Provides a singular POI point paired with an array of correct H3 indices to simulate a perfect 1-N overlap.
    * Tested Rules: [REG-H3-CLIP-XX].
    * Expected Outcome: The point yields exactly one clipped fragment intersecting successfully inside its host hexagonal cell.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_clipped_res10", resolution=10, expected_geom_type="MULTIPOINT")
    
    assert processor.verify_row_count("out_clipped_res10", 1), "[REG-H3-CLIP-XX] Spatial Clipping Violation: Clipping did not generate any fragments."
    assert processor.verify_valid_h3_index("out_clipped_res10"), "[REG-H3-CLIP-XX] Spatial Clipping Violation: Generated fragment has an invalid H3 index."

def test_step3_clipped_schema(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Ensure the 1-N generated fragments respect the minimalist schema required for fast analytics.
    * Test Data Rationale: Validates column creation on a standard filtered POI mock.
    * Tested Rules: [REG-H3-SCH-02].
    * Expected Outcome: The table comprises exclusively the H3 index, Entity ID, and the trimmed Geometry.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_schema_res10", resolution=10, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_schema_types("out_schema_res10", expected_schema), "[REG-H3-SCH-02] Schema Violation: Clipped schema data types mismatch."

def test_step3_empty_state_resilience(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Secure the pipeline's robustness when confronted with a dataset containing 0 rows.
    * Test Data Rationale: Inputs a formally constructed table carrying columns but strictly zero rows.
    * Tested Rules: [GLOBAL-ARC-14].
    * Expected Outcome: The step successfully constructs an empty resulting table mimicking the required lightweight schema without triggering SQL panic.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_empty_master(memory_db)
    processor.process_clipping(source_expression, "out_empty_res10", resolution=10, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_row_count("out_empty_res10", 0), "[GLOBAL-ARC-14] Empty State Resilience Violation: Empty input must produce empty output."
    assert processor.verify_schema_types("out_empty_res10", expected_schema), "[GLOBAL-ARC-14] Empty State Resilience Violation: Schema was lost on Empty State."

def test_step3_micro_debris_pruning(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate that micro-debris generated by ST_Intersection are actively purged to prevent topology pollution.
    * Test Data Rationale: Uses a 0.25 m2 polygon and a 0.05m line mapped inside an H3 cell.
    * Tested Rules: [REG-GEO-PRN-01].
    * Expected Outcome: The default pruning thresholds (1.0m2 for polygons, 0.1m for lines) should completely eliminate these fragments.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_debris_master(memory_db)
    
    processor.process_clipping(source_expression, "out_debris_poly", resolution=10, expected_geom_type="MULTIPOLYGON", prune_area=1.0)
    count_poly = memory_db.execute("SELECT COUNT(*) FROM out_debris_poly WHERE id = 'micro_poly'").fetchone()[0]
    
    processor.process_clipping(source_expression, "out_debris_line", resolution=10, expected_geom_type="MULTILINESTRING", prune_length=0.1)
    count_line = memory_db.execute("SELECT COUNT(*) FROM out_debris_line WHERE id = 'micro_line'").fetchone()[0]
    
    assert count_poly == 0, "[REG-GEO-PRN-01] Pruning Violation: Polygon fragment < 1.0 m2 was not deleted."
    assert count_line == 0, "[REG-GEO-PRN-01] Pruning Violation: Line fragment < 0.1 m was not deleted."
    
# --- MIXIN CONTRACT TESTS ---
class TestStep3Contracts(GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin):
    def get_processor(self, memory_db):
        return Step3Processor(memory_db)

    def get_multithread_tasks(self):
        return [8, 9, 10]

    def execute_multithread_worker(self, config, task):
        res = task
        conn = get_duckdb_connection(config, context_id=f"test3_res{res}")
        source_table = create_mock_filtered_master(conn)
        processor = Step3Processor(conn)
        processor.process_clipping(source_table, f"out_res{res}", resolution=res, expected_geom_type="MULTIPOINT")
        count = conn.execute(f"SELECT COUNT(*) FROM out_res{res}").fetchone()[0]
        conn.close()
        return count

    # Implement BlobHydrationContractMixin interfaces
    def get_blob_mock_table(self, conn):
        return create_mock_blob_master(conn)

    def execute_blob_processing(self, processor, table_name):
        processor.process_clipping(table_name, "out_blob_mixin", resolution=10, expected_geom_type="MULTIPOINT")