# tests/test_logic_step_2.py
import duckdb
import pytest
from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin

def create_mock_master_places(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert distinct mock rows tracking varying levels of Overture confidence scores and POI categories.
    3. Return table reference string.
    """
    # 1. Define temporary table name.
    table_name = "mock_master_places"
    # 2. Insert distinct mock rows tracking varying levels of Overture confidence scores and POI categories.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'plc_valid' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.85, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        SELECT 'plc_low_conf' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.40, 'categories': {{'primary': 'restaurant'}}}} AS misc, [123456789] AS h3_res11
        UNION ALL
        SELECT 'plc_wrong_cat' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry, 'places' AS theme, 'place' AS type, 1 AS version, {{'confidence': 0.90, 'categories': {{'primary': 'car_repair'}}}} AS misc, [123456789] AS h3_res11
    """)
    # 3. Return table reference string.
    return table_name

def create_mock_master_buildings(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert mock rows representing valid structural outlines alongside micro-polygons (artifacts) and semantically invalid ruins.
    3. Return table reference string.
    """
    # 1. Define temporary table name.
    table_name = "mock_master_buildings"
    # 2. Insert mock rows representing valid structural outlines alongside micro-polygons (artifacts) and semantically invalid ruins.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'bld_valid' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'bld_tiny' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'residential'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'bld_ruin' AS id, ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')) AS geometry, 'buildings' AS theme, 'building' AS type, 1 AS version, {{'class': 'ruin'}} AS misc, [123] AS h3_res11
    """)
    # 3. Return table reference string.
    return table_name

def create_mock_master_transportation(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert mock road segment rows blending primary routing networks with unauthorized minor tracks.
    3. Return table reference string.
    """
    # 1. Define temporary table name.
    table_name = "mock_master_transportation"
    # 2. Insert mock road segment rows blending primary routing networks with unauthorized minor tracks.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'trp_valid' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'primary'}} AS misc, [123] AS h3_res11
        UNION ALL
        SELECT 'trp_track' AS id, ST_Multi(ST_GeomFromText('LINESTRING(0 0, 10 10)')) AS geometry, 'transportation' AS theme, 'segment' AS type, 1 AS version, {{'class': 'track'}} AS misc, [123] AS h3_res11
    """)
    # 3. Return table reference string.
    return table_name

def create_mock_missing_struct_key(conn: duckdb.DuckDBPyConnection) -> str:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define temporary table name.
    2. Insert a mock row explicitly simulating a sparse GeoParquet structure where the required analytical semantic struct key is completely absent.
    3. Return table reference string.
    """
    # 1. Define temporary table name.
    table_name = "mock_missing_struct_key"
    # 2. Insert a mock row explicitly simulating a sparse GeoParquet structure where the required analytical semantic struct key is completely absent.
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'feat_1' AS id, ST_Multi(ST_GeomFromText('POINT(0 0)')) AS geometry, 'base' AS theme, 'bathymetry' AS type, 1 AS version, {{'sources': 'osm'}} AS misc, [123] AS h3_res11
    """)
    # 3. Return table reference string.
    return table_name

# --- ATOMIC TESTS ---
def test_places_confidence_filter(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate the aggressive pruning of low-confidence Overture POIs based on a numerical threshold.
    * Test Data Rationale: Utilizes 3 mock places representing variations of confidence (0.85, 0.40, and 0.90 with a wrong category) to isolate confidence evaluation.
    * Tested Rules: [REG-PLC-QUAL-01].
    * Expected Outcome: Rows possessing a confidence strictly beneath 0.70 are permanently purged, regardless of their semantic validity.
    * Example: An unverified historical shop with 0.40 confidence is removed, leaving only the certified >0.70 locations.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_places(memory_db), "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.70)
    
    assert processor.verify_survival("out_conf", "plc_valid"), "[REG-PLC-QUAL-01] Confidence Filter Violation: High confidence entity was incorrectly eliminated."
    assert processor.verify_elimination("out_conf", "plc_low_conf"), "[REG-PLC-QUAL-01] Confidence Filter Violation: Low confidence entity was not eliminated."
    assert processor.verify_survival("out_conf", "plc_wrong_cat"), "[REG-PLC-QUAL-01] Confidence Filter Violation: Entity with sufficient confidence but wrong category should survive the confidence step."

def test_places_semantic_filter(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Guarantee the rigid adherence to the target Semantic Dictionary by eliminating unrequested feature categories.
    * Test Data Rationale: Applies a semantic "restaurant" filter over places exhibiting valid and invalid business categories.
    * Tested Rules: [REG-FLT-SEM-01].
    * Expected Outcome: Only items mirroring the configuration array parameters survive the filtration pass.
    * Example: A 'car_repair' entity is systematically deleted when extracting a 'restaurant' dataset.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_places(memory_db), "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert processor.verify_survival("out_sem", "plc_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Valid category entity was incorrectly eliminated."
    assert processor.verify_survival("out_sem", "plc_low_conf"), "[REG-FLT-SEM-01] Semantic Filter Violation: Entity with matching category should survive semantic filter regardless of confidence."
    assert processor.verify_elimination("out_sem", "plc_wrong_cat"), "[REG-FLT-SEM-01] Semantic Filter Violation: Entity with unauthorized category was not eliminated."

def test_buildings_area_filter(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate physical surface restrictions specifically targeted at Overture's structural footprints to bypass micro-artifacts.
    * Test Data Rationale: Pits a normal-sized building polygon against a 1 square meter structural artifact.
    * Tested Rules: [REG-FLT-GEO-01].
    * Expected Outcome: Polygons reporting an ST_Area() below the rigid 20.0 squared meters parameter are dropped.
    * Example: An anomalous 1x1 meter polygon simulating a misclassified trashcan is dropped.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_buildings(memory_db), "out_area", "buildings", "building", categories_filter=["*"])
    
    assert processor.verify_survival("out_area", "bld_valid"), "[REG-FLT-GEO-01] Spatial Filter Violation: Building with valid area was incorrectly eliminated."
    assert processor.verify_elimination("out_area", "bld_tiny"), "[REG-FLT-GEO-01] Spatial Filter Violation: Micro-polygon (area < 20m2) was not eliminated."
    assert processor.verify_survival("out_area", "bld_ruin"), "[REG-FLT-GEO-01] Spatial Filter Violation: Building with valid area was incorrectly eliminated."

def test_buildings_semantic_filter(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate that the universal semantic contract is equally applied to spatial polygons (e.g. `buildings_building`).
    * Test Data Rationale: Verifies the pipeline can filter building arrays using struct parameters instead of point data.
    * Tested Rules: [REG-FLT-SEM-01].
    * Expected Outcome: A building categorized outside the authorized schema (e.g., "ruin") is deleted.
    * Example: Isolating only 'residential' real-estate geometries.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_buildings(memory_db), "out_sem_bld", "buildings", "building", categories_filter=["residential"])
    
    assert processor.verify_survival("out_sem_bld", "bld_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Valid category building was incorrectly eliminated."
    assert processor.verify_elimination("out_sem_bld", "bld_ruin"), "[REG-FLT-SEM-01] Semantic Filter Violation: Building with unauthorized category was not eliminated."

def test_transportation_semantic_filter(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Validate the extraction of highly specific road classifications required for subsequent local Valhalla routing (Step 4).
    * Test Data Rationale: Tests linear spatial items filtering by isolating target arterial connections.
    * Tested Rules: [REG-FLT-SEM-01].
    * Expected Outcome: Small minor traces, unpaved ways, or tracks are purged prior to graph generation.
    * Example: A rural 'track' segment is rejected while a 'primary' avenue is retained.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_master_transportation(memory_db), "out_filtered_transportation", "transportation", "segment", categories_filter=["motorway", "primary", "residential"])
    
    assert processor.verify_survival("out_filtered_transportation", "trp_valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Valid category transportation segment was incorrectly eliminated."
    assert processor.verify_elimination("out_filtered_transportation", "trp_track"), "[REG-FLT-SEM-01] Semantic Filter Violation: Transportation segment with unauthorized category was not eliminated."

def test_missing_struct_key_resilience(memory_db):
    """
    [GLOBAL-DOC-3] Test Documentation:
    * Objective: Prove the architecture's capacity to gracefully interpret incomplete or sparse metadata dicts without producing `duckdb.BinderException` crashes.
    * Test Data Rationale: Feeds an entity explicitly deprived of the queried 'misc.class' dictionary path.
    * Tested Rules: [GLOBAL-ARC-15].
    * Expected Outcome: The Python introspection intercepts the missing element and converts the SQL logic to gracefully evaluate the entire file payload as 0 matched rows.
    * Example: An ocean bathymetry feature with no designated structural class is safely filtered out rather than causing a pipeline termination.
    """
    processor = Step2Processor(memory_db)
    processor.process_feature(create_mock_missing_struct_key(memory_db), "out_resilient", "base", "bathymetry", categories_filter=["ocean"])
    
    assert processor.verify_row_count("out_resilient", 0), "[GLOBAL-ARC-15] Semantic Introspection Violation: Missing key should safely evaluate to 0 rows without crashing."

# --- MIXIN CONTRACT TESTS ---
class TestStep2Contracts(GeometryContractMixin, MultithreadContractMixin):
    def get_processor(self, memory_db):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Inject an active memory database to yield a configured Step2Processor.
        """
        # 1. Inject an active memory database to yield a configured Step2Processor.
        return Step2Processor(memory_db)

    def get_multithread_tasks(self):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Compile task signatures testing distinct Step 2 schema domains simultaneously.
        """
        # 1. Compile task signatures testing distinct Step 2 schema domains simultaneously.
        return [
            ("places", "place", create_mock_master_places, ["*"]),
            ("buildings", "building", create_mock_master_buildings, ["residential"]),
            ("transportation", "segment", create_mock_master_transportation, ["primary"])
        ]

    def execute_multithread_worker(self, config, task):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Unpack distinct task contexts (theme, type, query, filter arguments).
        2. Establish isolated memory thread connection mapping to a specific schema payload.
        3. Trigger strict semantic filtering validation.
        4. Measure final count of preserved rows.
        5. Terminate thread connection securely.
        """
        # 1. Unpack distinct task contexts (theme, type, query, filter arguments).
        theme, feature_type, mock_func, cat_filter = task
        # 2. Establish isolated memory thread connection mapping to a specific schema payload.
        conn = get_duckdb_connection(config, context_id=f"test2_{theme}")
        source_table = mock_func(conn)
        processor = Step2Processor(conn)
        # 3. Trigger strict semantic filtering validation.
        processor.process_feature(source_table, f"out_{theme}", theme, feature_type, categories_filter=cat_filter, confidence_threshold=0.7)
        # 4. Measure final count of preserved rows.
        res = conn.execute(f"SELECT COUNT(*) FROM out_{theme}").fetchone()[0]
        # 5. Terminate thread connection securely.
        conn.close()
        return res