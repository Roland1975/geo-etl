# tests/test_logic_step_3.py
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
    # 1. Resolve integer index for a predefined spatial coordinate.
    table_name = "mock_filtered_master"
    lat, lng = 50.80, 4.35
    if hasattr(h3, 'latlng_to_cell'): h_str = h3.latlng_to_cell(lat, lng, 11)
    else: h_str = h3.geo_to_h3(lat, lng, 11)
    
    # 2. Build a duckdb table simulating a semantic-filtered POI with resolution arrays.
    # [GLOBAL-ARC-10] Forcing OGC:CRS84 to avoid X/Y inversion
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'feat_1' AS id,
            ST_Transform(ST_Multi(ST_GeomFromText('POINT({lng} {lat})')), 'OGC:CRS84', 'EPSG:3812') AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res11,
            [{int(h_str, 16)}::BIGINT] AS h3_res10,
            [{int(h_str, 16)}::BIGINT] AS h3_res9
    """)
    # 3. Return name of generated temporary table.
    return table_name

def create_mock_blob_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Resolve integer index.
    2. Build a table explicitly converting the spatial object to a raw BLOB.
    3. Return table name.
    """
    # [GLOBAL-ARC-13] Simulates a GeoParquet read missing metadata where geometry is a BLOB.
    table_name = "mock_blob_master"
    lat, lng = 50.80, 4.35
    if hasattr(h3, 'latlng_to_cell'): h_str = h3.latlng_to_cell(lat, lng, 11)
    else: h_str = h3.geo_to_h3(lat, lng, 11)
    
    # 2. Build a table explicitly converting the spatial object to a raw BLOB.
    # [GLOBAL-ARC-10] Forcing OGC:CRS84 to avoid X/Y inversion
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT
            'blob_feat_1' AS id,
            ST_AsWKB(ST_Transform(ST_GeomFromText('POINT({lng} {lat})'), 'OGC:CRS84', 'EPSG:3812')) AS geometry,
            [{int(h_str, 16)}::BIGINT] AS h3_res11
    """)
    # 3. Return table name.
    return table_name

def create_mock_empty_master(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Create an explicitly empty table defining the master schema without rows.
    2. Return table name.
    """
    # 1. Create an explicitly empty table defining the master schema without rows.
    # [GLOBAL-ARC-14] Simulates an Empty State.
    table_name = "mock_empty_master"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} (
            id VARCHAR, geometry GEOMETRY, h3_res11 BIGINT[], h3_res10 BIGINT[], h3_res9 BIGINT[]
        )
    """)
    # 2. Return table name.
    return table_name

# --- ATOMIC TESTS ---
def test_step3_intersection(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate the surgical ST_Intersection cutting geometries against dynamically generated H3 boundaries.
    * Test Data Rationale: Provides a singular POI point paired with an array of correct H3 indices to simulate a perfect 1-N overlap.
    * Tested Rules: [REG-H3-CLIP-XX].
    * Expected Outcome: The point yields exactly one clipped fragment intersecting successfully inside its host hexagonal cell.
    * Example: A point located entirely inside cell ID `12345` translates to one identical spatial fragment carrying the `12345` identifier.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_clipped_res11", resolution=11, expected_geom_type="MULTIPOINT")
    
    assert processor.verify_row_count("out_clipped_res11", 1), "[REG-H3-CLIP-XX] Spatial Clipping Violation: Clipping did not generate any fragments."
    assert processor.verify_valid_h3_index("out_clipped_res11"), "[REG-H3-CLIP-XX] Spatial Clipping Violation: Generated fragment has an invalid H3 index."

def test_step3_clipped_schema(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Ensure the 1-N generated fragments respect the minimalist schema required for fast analytics.
    * Test Data Rationale: Validates column creation on a standard filtered POI mock.
    * Tested Rules: [REG-H3-SCH-02].
    * Expected Outcome: The table comprises exclusively the H3 index, Entity ID, and the trimmed Geometry.
    * Example: The complex `misc` struct is correctly dropped to conserve RAM in downstream queries.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_schema_res11", resolution=11, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_schema_types("out_schema_res11", expected_schema), "[REG-H3-SCH-02] Schema Violation: Clipped schema data types mismatch."

def test_step3_empty_state_resilience(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Secure the pipeline's robustness when confronted with a dataset containing 0 rows (e.g. filtered out aggressively in Step 2).
    * Test Data Rationale: Inputs a formally constructed table carrying columns but strictly zero rows.
    * Tested Rules: [GLOBAL-ARC-14].
    * Expected Outcome: The step successfully constructs an empty resulting table mimicking the required lightweight schema without triggering SQL panic.
    * Example: Input is 0 rows; Output is 0 rows containing `h3_index`, `id`, `clipped_geom`.
    """
    processor = Step3Processor(memory_db)
    source_expression = create_mock_empty_master(memory_db)
    processor.process_clipping(source_expression, "out_empty_res11", resolution=11, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_row_count("out_empty_res11", 0), "[GLOBAL-ARC-14] Empty State Resilience Violation: Empty input must produce empty output."
    assert processor.verify_schema_types("out_empty_res11", expected_schema), "[GLOBAL-ARC-14] Empty State Resilience Violation: Schema was lost on Empty State."
    
# --- MIXIN CONTRACT TESTS ---
class TestStep3Contracts(GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin):
    def get_processor(self, memory_db):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Initialize Step3Processor for mixin validations.
        """
        # 1. Initialize Step3Processor for mixin validations.
        return Step3Processor(memory_db)

    def get_multithread_tasks(self):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Generate concurrent tasks mapped by varying H3 resolution depths.
        """
        # 1. Generate concurrent tasks mapped by varying H3 resolution depths.
        return [9, 10, 11]

    def execute_multithread_worker(self, config, task):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Extract the resolution variable defining the thread scope.
        2. Set up an isolated database connection strictly mapped to this resolution.
        3. Launch the clipping processing logic securely.
        4. Validate row outputs and dispose of the connection properly.
        """
        # 1. Extract the resolution variable defining the thread scope.
        res = task
        # 2. Set up an isolated database connection strictly mapped to this resolution.
        conn = get_duckdb_connection(config, context_id=f"test3_res{res}")
        source_table = create_mock_filtered_master(conn)
        processor = Step3Processor(conn)
        # 3. Launch the clipping processing logic securely.
        processor.process_clipping(source_table, f"out_res{res}", resolution=res, expected_geom_type="MULTIPOINT")
        # 4. Validate row outputs and dispose of the connection properly.
        count = conn.execute(f"SELECT COUNT(*) FROM out_res{res}").fetchone()[0]
        conn.close()
        return count

    # Implement BlobHydrationContractMixin interfaces
    def get_blob_mock_table(self, conn):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Proxy execution to create the binary-formatted mock table.
        """
        # 1. Proxy execution to create the binary-formatted mock table.
        return create_mock_blob_master(conn)

    def execute_blob_processing(self, processor, table_name):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Inject the binary mock directly into the core clipping algorithm.
        """
        # 1. Inject the binary mock directly into the core clipping algorithm.
        processor.process_clipping(table_name, "out_blob_mixin", resolution=11, expected_geom_type="MULTIPOINT")