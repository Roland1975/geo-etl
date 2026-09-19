# VERSION ID: TS328
import duckdb
import pytest
import h3
from typing import List, Any, Dict
from core.logic_step_3 import Step3Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin

def create_mock_filtered_master(conn: duckdb.DuckDBPyConnection) -> str:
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
    table_name = "mock_empty_master"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} (
            id VARCHAR, geometry GEOMETRY, h3_res10 BIGINT[], h3_res9 BIGINT[], h3_res8 BIGINT[]
        )
    """)
    return table_name

def create_mock_debris_master(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_debris_master"
    h_str = "8a186411516ffff"
    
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
def test_step3_intersection(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_clipped_res10", resolution=10, expected_geom_type="MULTIPOINT")
    
    assert processor.verify_row_count("out_clipped_res10", 1), "[REG-H3-CLIP-XX] Spatial Clipping Violation."
    assert processor.verify_valid_h3_index("out_clipped_res10"), "[REG-H3-CLIP-XX] Spatial Clipping Violation."

def test_step3_clipped_schema(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step3Processor(memory_db)
    source_expression = create_mock_filtered_master(memory_db)
    processor.process_clipping(source_expression, "out_schema_res10", resolution=10, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_schema_types("out_schema_res10", expected_schema), "[REG-H3-SCH-02] Schema Violation."

def test_step3_empty_state_resilience(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step3Processor(memory_db)
    source_expression = create_mock_empty_master(memory_db)
    processor.process_clipping(source_expression, "out_empty_res10", resolution=10, expected_geom_type="MULTIPOINT")
    expected_schema = {"h3_index": "BIGINT", "id": "VARCHAR", "clipped_geom": "GEOMETRY"}
    
    assert processor.verify_row_count("out_empty_res10", 0), "[GLOBAL-ARC-14] Empty State Resilience Violation."
    assert processor.verify_schema_types("out_empty_res10", expected_schema), "[GLOBAL-ARC-14] Empty State Resilience Violation."

def test_step3_micro_debris_pruning(memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step3Processor(memory_db)
    source_expression = create_mock_debris_master(memory_db)
    
    processor.process_clipping(source_expression, "out_debris_poly", resolution=10, expected_geom_type="MULTIPOLYGON", prune_area=1.0)
    res_poly = memory_db.execute("SELECT COUNT(*) FROM out_debris_poly WHERE id = 'micro_poly'").fetchone()
    count_poly = res_poly[0] if res_poly else 0
    
    processor.process_clipping(source_expression, "out_debris_line", resolution=10, expected_geom_type="MULTILINESTRING", prune_length=0.1)
    res_line = memory_db.execute("SELECT COUNT(*) FROM out_debris_line WHERE id = 'micro_line'").fetchone()
    count_line = res_line[0] if res_line else 0
    
    assert count_poly == 0, "[REG-GEO-PRN-01] Pruning Violation: Polygon fragment < 1.0 m2 was not deleted."
    assert count_line == 0, "[REG-GEO-PRN-01] Pruning Violation: Line fragment < 0.1 m was not deleted."
    
# --- MIXIN CONTRACT TESTS ---
class TestStep3Contracts(GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin):
    def get_processor(self, memory_db: duckdb.DuckDBPyConnection) -> Step3Processor:
        return Step3Processor(memory_db)

    def get_multithread_tasks(self) -> List[Any]:
        return [8, 9, 10]

    def execute_multithread_worker(self, config: Dict[str, Any], task: Any) -> int:
        resolution = int(task)
        conn = get_duckdb_connection(config, context_id=f"test3_res{resolution}")
        source_table = create_mock_filtered_master(conn)
        processor = Step3Processor(conn)
        processor.process_clipping(source_table, f"out_res{resolution}", resolution=resolution, expected_geom_type="MULTIPOINT")
        
        res_query = conn.execute(f"SELECT COUNT(*) FROM out_res{resolution}").fetchone()
        count = res_query[0] if res_query else 0
        conn.close()
        return int(count)

    def get_blob_mock_table(self, conn: duckdb.DuckDBPyConnection) -> str:
        return create_mock_blob_master(conn)

    def execute_blob_processing(self, processor: Step3Processor, table_name: str) -> None:
        processor.process_clipping(table_name, "out_blob_mixin", resolution=10, expected_geom_type="MULTIPOINT")