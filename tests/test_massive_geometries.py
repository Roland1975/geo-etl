
# tests/test_massive_geometries.py
import duckdb
import pytest
from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection

def create_mock_massive_ocean(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert a mock row containing an artificially massive polygon simulating the Atlantic Ocean.
    3. Return table reference string.
    """
    table_name = "mock_massive_ocean"
    # Simulates a giant polygon spanning from -70 to 70 longitude/latitude (encompassing Uccle at 50.81 N)
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'ocean_1' AS id, 
               ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))')) AS geometry, 
               'base' AS theme, 'bathymetry' AS type, 1 AS version, 
               {{'depth': 5000}} AS misc, 
               -- BBOX simulating the massive extent
               {{'xmin': -70.0, 'ymin': -70.0, 'xmax': 70.0, 'ymax': 70.0}} AS bbox
    """)
    return table_name

def create_mock_edge_touching_polygon(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert a mock polygon that exactly shares a single boundary line with the tiny TOI BBOX, forcing degradation upon intersection.
    3. Return table reference string.
    """
    table_name = "mock_edge_polygon"
    # Polygon placed exactly adjacent to the northern edge of the TOI (50.818)
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'bld_edge' AS id, 
               ST_Multi(ST_GeomFromText('POLYGON((4.34 50.818, 4.375 50.818, 4.375 50.820, 4.34 50.820, 4.34 50.818))')) AS geometry, 
               'buildings' AS theme, 'building' AS type, 1 AS version, 
               {{'class': 'residential'}} AS misc, 
               {{'xmin': 4.34, 'ymin': 50.818, 'xmax': 4.375, 'ymax': 50.820}} AS bbox
    """)
    return table_name

class TestMassiveGeometriesResilience:
    """
    Validates extreme edge cases discovered during processing of tiny TOIs against massive topological features.
    """

    @pytest.fixture
    def memory_db(self):
        """Yields an isolated DuckDB connection enforcing [GLOBAL-ARC-20] constraints."""
        conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="test_massive")
        yield conn
        conn.close()

    @pytest.fixture
    def tiny_toi_bbox(self):
        """Simulates the tiny Uccle Bounding Box."""
        return [4.34, 50.808, 4.375, 50.818]

    def test_massive_polygon_clipping_resilience(self, memory_db, tiny_toi_bbox):
        """
        [GLOBAL-DOC-3] Test Documentation:
        * Objective: Ensure a massive global polygon does not trigger OOM and is strictly clipped to the TOI geometry before H3 allocation.
        * Test Data Rationale: A polygon covering 19,600 square degrees intersected with a 0.00035 square degree TOI.
        * Tested Rules: [REG-GEO-CLIP-01].
        * Expected Outcome: The resulting geometry area must be extremely small (bounded strictly by the TOI), and the operation must complete successfully.
        """
        source_table = create_mock_massive_ocean(memory_db)
        processor = Step1Processor(memory_db, tiny_toi_bbox, h3_resolutions=[8])
        
        # Will crash if [REG-GEO-CLIP-01] is not respected (OOM during H3 polyfill)
        processor.process_feature(source_table, "out_ocean", "base", "bathymetry")
        
        # Verify the geometry was actually clipped and is no longer massive
        # Reprojecting both to WGS84 for area comparison sanity check
        res = memory_db.execute("""
            SELECT ST_Area(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')) 
            FROM out_ocean
        """).fetchone()[0]
        
        # The area should be strictly bounded by the TOI dimensions (approx width 0.035 * height 0.010 degrees)
        assert res < 0.001, f"[REG-GEO-CLIP-01] Violation: Output geometry area {res} is massive. Clipping failed."

    def test_geometric_degradation_rejection(self, memory_db, tiny_toi_bbox):
        """
        [GLOBAL-DOC-3] Test Documentation:
        * Objective: Validate that intersecting a polygon purely on its outer boundary correctly evaluates to a degraded geometry and is safely discarded.
        * Test Data Rationale: A building polygon that shares only a single line with the TOI Bounding Box.
        * Tested Rules: [GLOBAL-ARC-19], [GLOBAL-ARC-10].
        * Expected Outcome: The intersection yields a LINESTRING. Because the schema expects MULTIPOLYGON, the degraded row must be silently dropped, returning 0 rows.
        """
        source_table = create_mock_edge_touching_polygon(memory_db)
        processor = Step1Processor(memory_db, tiny_toi_bbox, h3_resolutions=[8])
        
        processor.process_feature(source_table, "out_degraded", "buildings", "building")
        
        # Verify the degraded geometry was safely rejected resulting in an empty state
        count = memory_db.execute("SELECT COUNT(*) FROM out_degraded").fetchone()[0]
        assert count == 0, f"[GLOBAL-ARC-19] Violation: Expected 0 rows due to geometric degradation, found {count}."