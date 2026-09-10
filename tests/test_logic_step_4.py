# tests/test_logic_step_4.py
import duckdb
import pytest
import json
import requests
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin

def create_mock_places_for_valhalla(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [CTX-01] Generates mock input conforming to Step 2 filtered output (EPSG:3812).
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Provide 2 distinct Points representing POIs stored strictly in Lambert 2008 format.
    2. Write and output mock table.
    """
    # 1. Provide 2 distinct Points representing POIs stored strictly in Lambert 2008 format.
    table_name = "mock_places_valhalla"
    # 2. Write and output mock table.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'plc_1' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry
        UNION ALL
        SELECT 'plc_2' AS id, ST_Multi(ST_GeomFromText('POINT(149000 170000)')) AS geometry
    """)
    return table_name

def create_mock_blob_places_for_valhalla(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-ARC-13] Simulates a GeoParquet read missing metadata where geometry is a BLOB.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Provide Point geometry strictly cast as raw WKB BLOB to test system hydration.
    2. Write and output mock table.
    """
    # 1. Provide Point geometry strictly cast as raw WKB BLOB to test system hydration.
    table_name = "mock_blob_places_valhalla"
    # 2. Write and output mock table.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'blob_1' AS id, ST_AsWKB(ST_Multi(ST_GeomFromText('POINT(148000 169000)'))) AS geometry
    """)
    return table_name

def mock_valhalla_valid_response(*args, **kwargs):
    """
    [REG-VAL-02] Simulates valid Valhalla API response.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Returns a MagicMock conforming to the standard Valhalla feature collection.
    2. Injects a simple Polygon structure imitating a routing contour map.
    """
    # 1. Returns a MagicMock conforming to the standard Valhalla feature collection.
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    # 2. Injects a simple Polygon structure imitating a routing contour map.
    mock_response.json.return_value = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"contour": 5}, "geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]]}}]
    }
    return mock_response

def mock_valhalla_invalid_response(*args, **kwargs):
    """
    [GLOBAL-ARC-16] Simulates a malformed Valhalla response missing the coordinates array.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Return a MagicMock stripping the necessary inner `coordinates` array to force a parsing failure.
    """
    # 1. Return a MagicMock stripping the necessary inner `coordinates` array to force a parsing failure.
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": {"type": "Polygon"}}] # coordinates are missing!
    }
    return mock_response

# --- ATOMIC TESTS ---
@patch('requests.Session.post')
def test_dynamic_smoothing_profiles(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Verify that the PyArrow HTTP worker correctly maps the configured `denoise` and `generalize` parameters based on the matrix (costing x contour).
    * Test Data Rationale: Feeds an explicit mock dict assigning extreme generalization (500m) to a 15-minute auto routing.
    * Tested Rules: [REG-VAL-03].
    * Expected Outcome: The intercepted HTTP JSON payload must explicitly contain `denoise: 0.8` and `generalize: 500`.
    * Example: An auto route at 15m gets highly simplified compared to a pedestrian route at 5m.
    """
    mock_post.side_effect = mock_valhalla_valid_response
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla", smoothing_profiles=mock_profiles)
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_smooth", "auto", [15])
    
    # Extract the payload passed to the last requests.Session.post call
    call_args = mock_post.call_args[1]['json']
    
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation: The requested 'denoise' parameter was not properly injected into the payload."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation: The requested 'generalize' parameter was not properly injected into the payload."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_udf_optimizer_double_execution_prevention(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Verify that the DuckDB SQL optimizer does not evaluate the Valhalla UDF multiple times per row (e.g., once for the WHERE IS NOT NULL clause, and once for the SELECT projection).
    * Test Data Rationale: Feeds exactly 2 POIs into the pipeline with a single contour.
    * Tested Rules: [GLOBAL-ARC-16].
    * Expected Outcome: The Python UDF and the underlying HTTP POST requests must be executed exactly the number of times expected (2 POIs * 1 contour = 2 total requests), without any duplication.
    * Example: Without `side_effects=True`, the optimizer would trigger 4 calls for 2 POIs because it separates conditions from projections. This test rigorously blocks performance regressions.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_optimizer", "auto", [5])
    
    assert processor.processed_calls == 2, "[GLOBAL-ARC-16] Optimizer Leak Violation: The internal progress tracker detected duplicated UDF executions."
    assert mock_post.call_count == 2, "[GLOBAL-ARC-16] Optimizer Leak Violation: The UDF was evaluated multiple times per row. Ensure `side_effects=True` is set in create_function."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_isochrone_reprojection(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate coordinate conversion round-trip and strict geometric MULTIPOLYGON output constraints utilizing Arrow batches.
    * Test Data Rationale: Consumes 2 POI points initially stored in EPSG:3812 metric coordinates.
    * Tested Rules: [REG-VAL-02], [GLOBAL-ARC-10], [GLOBAL-ARC-20].
    * Expected Outcome: Points must be silently translated to WGS84 for the API, then returned GeoJSON shapes must be translated back to EPSG:3812 MULTIPOLYGONs via vectorized PyArrow chunks.
    * Example: An output isochrone will successfully possess bounds > 10000m reflecting strict adherence to the Belgian CRS.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_isochrones", "auto", [5])
    
    count = memory_db.execute("SELECT COUNT(*) FROM out_isochrones").fetchone()[0]
    assert count == 2, "[REG-VAL-02] Row Count Mismatch: Should have properly inserted 2 isochrone geometries."
    
    geom_type = memory_db.execute("SELECT DISTINCT ST_GeometryType(isochrone_geom) FROM out_isochrones").fetchone()[0]
    assert geom_type.upper() == "MULTIPOLYGON", "[GLOBAL-ARC-10] Geometric Contract Violation: Output isochrones must be MULTIPOLYGON."
    
    xmin = memory_db.execute("SELECT ST_XMin(isochrone_geom) FROM out_isochrones LIMIT 1").fetchone()[0]
    assert xmin > 10000, "[REG-VAL-02] Reprojection Failure: Isochrone coordinate bounds do not match EPSG:3812."

@patch('requests.Session.post', side_effect=mock_valhalla_invalid_response)
def test_valhalla_malformed_response_enforcement(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Ensure Python UDFs actively trap and escalate malformed JSON components originating from external REST APIs inside multithreaded batches.
    * Test Data Rationale: Valid points trigger the query, but the patched API mock forcibly returns a Feature dictionary completely stripped of the mandatory `coordinates` structure.
    * Tested Rules: [GLOBAL-ARC-16].
    * Expected Outcome: The system must not swallow the error silently. An explicit [REG-VAL-02] tagged ValueError must bubble up natively, triggering DuckDB's InvalidInputException.
    * Example: An API glitch generating `{type: Polygon}` without underlying geometry halts the pipeline with an explicit exception.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    # DuckDB wraps UDF Python exceptions inside an InvalidInputException but preserves the error message
    # [GLOBAL-ARC-17] Testing that the explicit [REG-VAL-02] tag is bubbled up
    with pytest.raises(duckdb.InvalidInputException, match=r"\[REG-VAL-02\]"):
        processor.process_isochrones(source_table, "out_malformed", "auto", [5])

@patch('requests.Session.post', side_effect=requests.exceptions.ConnectionError("API Down"))
def test_valhalla_empty_state_resilience(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Ensure the pipeline survives catastrophic occurrences where the routing API is entirely unreachable or completely offline.
    * Test Data Rationale: Applies a generic `requests.exceptions.ConnectionError` mimicking server denial.
    * Tested Rules: [GLOBAL-ARC-14], [GLOBAL-ARC-16].
    * Expected Outcome: By mandating `null_handling="special"` in the UDF [GLOBAL-ARC-16], DuckDB correctly tolerates the Python layer returning `None`. The execution gracefully yields an empty table [GLOBAL-ARC-14] without throwing an `InvalidInputException`.
    * Example: A routing execution on an offline container results in 0 rows securely containing the `isochrone_geom` column template.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_isochrones_empty", "auto", [5])
    
    # [GLOBAL-ARC-17] Tagged Assertions
    count = memory_db.execute("SELECT COUNT(*) FROM out_isochrones_empty").fetchone()[0]
    assert count == 0, "[GLOBAL-ARC-14] Empty State Violation: A failed routing connection should safely yield 0 rows."
    
    columns = [row[0] for row in memory_db.execute("DESCRIBE out_isochrones_empty").fetchall()]
    assert "isochrone_geom" in columns, "[GLOBAL-ARC-14] Empty State Violation: Table schema was lost during a failed routing iteration."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_progress_and_memory_tracking(mock_post, memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate the accurate real-time progress calculations and verify thread-safe peak memory tracking processing chunks.
    * Test Data Rationale: Inputs exactly 2 POIs multiplied by exactly 2 time contours yielding exactly 4 determinable thread operations handled by Arrow.
    * Tested Rules: [GLOBAL-ARC-18], [GLOBAL-ARC-19].
    * Expected Outcome: The tracking module locks precisely 4 isolated calls (grouped by batch length) and registers a positive Resident Set Size (RSS) greater than 0.
    * Example: 2 POIs assessed against 5 and 10-minute models updates the class progress properties 4 independent times sequentially.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    # Processing 2 POIs with 2 contours (5 and 10 mins) = 4 expected iterations
    processor.process_isochrones(source_table, "out_tracking", "auto", [5, 10])
    
    # [GLOBAL-ARC-17] Tagged Assertions
    assert processor.total_calls == 4, "[GLOBAL-ARC-19] Progress Tracking Violation: Expected total calls miscalculated before UDF execution."
    assert processor.processed_calls == 4, "[GLOBAL-ARC-19] Progress Tracking Violation: Processed calls did not successfully iterate and match the expected total."
    assert processor.peak_memory_mb > 0.0, "[GLOBAL-ARC-18] Memory Tracking Violation: Peak memory footprint (RSS) was not captured during the UDF execution."

# --- MIXIN CONTRACT TESTS ---
class TestStep4Contracts(GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin):
    """
    [GLOBAL-ARC-10] [GLOBAL-ARC-11] [GLOBAL-ARC-13] Inherits global Data Contracts testing.
    """
    def get_processor(self, memory_db):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Initialize Step4ValhallaProcessor for mixin validations.
        """
        # 1. Initialize Step4ValhallaProcessor for mixin validations.
        return Step4ValhallaProcessor(memory_db)

    def get_multithread_tasks(self):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Emulate tasks mirroring routing model cost profiles.
        """
        # 1. Emulate tasks mirroring routing model cost profiles.
        return ["auto", "bicycle", "pedestrian"]

    def execute_multithread_worker(self, config, task):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Set explicit mocking to override API HTTP behavior directly within thread borders.
        2. Assign task string logic to duckdb connection map.
        3. Retrieve output lengths and terminate context bounds.
        """
        # 1. Set explicit mocking to override API HTTP behavior directly within thread borders.
        costing = task
        # Mocking context inside the thread worker is mandatory for correct concurrent interception
        with patch('requests.Session.post', side_effect=mock_valhalla_valid_response):
            # 2. Assign task string logic to duckdb connection map.
            conn = get_duckdb_connection(config, context_id=f"test4_{costing}")
            source_table = create_mock_places_for_valhalla(conn)
            processor = Step4ValhallaProcessor(conn)
            
            processor.process_isochrones(source_table, f"out_{costing}", costing, [5])
            # 3. Retrieve output lengths and terminate context bounds.
            res = conn.execute(f"SELECT COUNT(*) FROM out_{costing}").fetchone()[0]
            conn.close()
            return res

    # Implement BlobHydrationContractMixin interfaces
    def get_blob_mock_table(self, conn):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Push execution towards binary simulated mock geometries table.
        """
        # 1. Push execution towards binary simulated mock geometries table.
        return create_mock_blob_places_for_valhalla(conn)

    def execute_blob_processing(self, processor, table_name):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Inject binary testing entity seamlessly into routing iteration loop.
        """
        # 1. Inject binary testing entity seamlessly into routing iteration loop.
        with patch('requests.Session.post', side_effect=mock_valhalla_valid_response):
            processor.process_isochrones(table_name, "out_blob_mixin", "auto", [5])