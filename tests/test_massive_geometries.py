# tests/test_massive_geometries.py
# VERSION ID: TMG31
import duckdb
import pytest
from typing import List, Generator
from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from tests.shared_contracts import get_mock_config

def create_mock_massive_ocean(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_massive_ocean"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'ocean_1' AS id, 
               ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))')) AS geometry, 
               'base' AS theme, 'bathymetry' AS type, 1 AS version, 
               {{'depth': 5000}} AS misc, 
               {{'xmin': -70.0, 'ymin': -70.0, 'xmax': 70.0, 'ymax': 70.0}} AS bbox
    """)
    return table_name

def create_mock_edge_touching_polygon(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_edge_polygon"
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

    @pytest.fixture
    def memory_db(self) -> Generator[duckdb.DuckDBPyConnection, None, None]:
        conn = get_duckdb_connection(get_mock_config(), context_id="test_massive")
        yield conn
        conn.close()

    @pytest.fixture
    def tiny_toi_bbox(self) -> List[float]:
        return [4.34, 50.808, 4.375, 50.818]

    def test_massive_polygon_clipping_resilience(self, memory_db: duckdb.DuckDBPyConnection, tiny_toi_bbox: List[float]) -> None:
        source_table = create_mock_massive_ocean(memory_db)
        processor = Step1Processor(memory_db, tiny_toi_bbox, h3_resolutions=[8])
        
        processor.process_feature(source_table, "out_ocean", "base", "bathymetry")
        
        res = memory_db.execute("""
            SELECT ST_Area(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')) 
            FROM out_ocean
        """).fetchone()
        area = float(res[0]) if res else 0.0
        
        assert area < 0.001, f"[REG-GEO-CLIP-01] Violation: Output geometry area {area} is massive. Clipping failed."

    def test_geometric_degradation_rejection(self, memory_db: duckdb.DuckDBPyConnection, tiny_toi_bbox: List[float]) -> None:
        source_table = create_mock_edge_touching_polygon(memory_db)
        processor = Step1Processor(memory_db, tiny_toi_bbox, h3_resolutions=[8])
        
        processor.process_feature(source_table, "out_degraded", "buildings", "building")
        
        res_count = memory_db.execute("SELECT COUNT(*) FROM out_degraded").fetchone()
        count = res_count[0] if res_count else 0
        assert count == 0, f"[GLOBAL-ARC-19] Violation: Expected 0 rows due to geometric degradation, found {count}."