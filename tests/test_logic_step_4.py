# tests/test_logic_step_4.py
# VERSION ID: TS432
import duckdb
import pytest
import requests
from unittest.mock import patch, MagicMock
from typing import List, Any, Dict
from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from tests.shared_contracts import GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin

def create_mock_places_for_valhalla(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_places_valhalla"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'plc_1' AS id, ST_Multi(ST_GeomFromText('POINT(148000 169000)')) AS geometry
        UNION ALL
        SELECT 'plc_2' AS id, ST_Multi(ST_GeomFromText('POINT(149000 170000)')) AS geometry
    """)
    return table_name

def create_mock_blob_places_for_valhalla(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_blob_places_valhalla"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'blob_1' AS id, ST_AsWKB(ST_Multi(ST_GeomFromText('POINT(148000 169000)'))) AS geometry
    """)
    return table_name

def mock_valhalla_valid_response(*args: Any, **kwargs: Any) -> MagicMock:
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"contour": 5}, "geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]]}}]
    }
    return mock_response

def mock_valhalla_invalid_response(*args: Any, **kwargs: Any) -> MagicMock:
    mock_response = MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": {"type": "Polygon"}}]
    }
    return mock_response

# --- ATOMIC TESTS ---
@patch('requests.Session.post')
def test_dynamic_smoothing_profiles(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    mock_post.side_effect = mock_valhalla_valid_response
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla", smoothing_profiles=mock_profiles)
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_smooth", "auto", [15])
    
    call_args = mock_post.call_args[1]['json']
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_udf_optimizer_double_execution_prevention(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_optimizer", "auto", [5])
    
    assert processor.processed_calls == 2, "[GLOBAL-ARC-16] Optimizer Leak Violation."
    assert mock_post.call_count == 2, "[GLOBAL-ARC-16] Optimizer Leak Violation."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_isochrone_reprojection(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_isochrones", "auto", [5])
    
    res = memory_db.execute("SELECT COUNT(*) FROM out_isochrones").fetchone()
    count = res[0] if res else 0
    assert count == 2, "[REG-VAL-02] Row Count Mismatch."
    
    res_geom = memory_db.execute("SELECT DISTINCT ST_GeometryType(isochrone_geom) FROM out_isochrones").fetchone()
    geom_type = str(res_geom[0]) if res_geom else ""
    assert geom_type.upper() == "MULTIPOLYGON", "[GLOBAL-ARC-10] Geometric Contract Violation."
    
    res_xmin = memory_db.execute("SELECT ST_XMin(isochrone_geom) FROM out_isochrones LIMIT 1").fetchone()
    xmin = float(res_xmin[0]) if res_xmin else 0.0
    assert xmin > 10000, "[REG-VAL-02] Reprojection Failure."

@patch('requests.Session.post', side_effect=mock_valhalla_invalid_response)
def test_valhalla_malformed_response_enforcement(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    with pytest.raises(duckdb.InvalidInputException, match=r"\[REG-VAL-02\]"):
        processor.process_isochrones(source_table, "out_malformed", "auto", [5])

@patch('requests.Session.post', side_effect=requests.exceptions.ConnectionError("API Down"))
def test_valhalla_api_failure_fail_fast(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-27] Validates that network interruptions are explicitly bubbled up 
    (Fail Fast) rather than silently returning an empty GeoParquet file.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    with pytest.raises(duckdb.InvalidInputException, match=r"API Down"):
        processor.process_isochrones(source_table, "out_isochrones_fail", "auto", [5])

@patch('requests.Session.post')
def test_valhalla_empty_state_resilience(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-14] Validates that processing an empty POI list correctly outputs 
    an empty table retaining the proper geometry schema without hitting the API.
    """
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    
    # FIX: Initialize the source table structure in memory_db before copying it
    create_mock_places_for_valhalla(memory_db)
    memory_db.execute("CREATE TEMP TABLE mock_empty_valhalla AS SELECT * FROM mock_places_valhalla WHERE 1=0")
    
    processor.process_isochrones("mock_empty_valhalla", "out_isochrones_empty", "auto", [5])
    
    res_emp = memory_db.execute("SELECT COUNT(*) FROM out_isochrones_empty").fetchone()
    count_emp = res_emp[0] if res_emp else 0
    assert count_emp == 0, "[GLOBAL-ARC-14] Empty State Violation."
    
    columns = [row[0] for row in memory_db.execute("DESCRIBE out_isochrones_empty").fetchall()]
    assert "isochrone_geom" in columns, "[GLOBAL-ARC-14] Empty State Violation."

@patch('requests.Session.post', side_effect=mock_valhalla_valid_response)
def test_progress_and_memory_tracking(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock-valhalla")
    source_table = create_mock_places_for_valhalla(memory_db)
    
    processor.process_isochrones(source_table, "out_tracking", "auto", [5, 10])
    
    assert processor.total_calls == 4, "[GLOBAL-ARC-19] Progress Tracking Violation."
    assert processor.processed_calls == 4, "[GLOBAL-ARC-19] Progress Tracking Violation."
    assert processor.peak_memory_mb > 0.0, "[GLOBAL-ARC-18] Memory Tracking Violation."

# --- MIXIN CONTRACT TESTS ---
class TestStep4Contracts(GeometryContractMixin, MultithreadContractMixin, BlobHydrationContractMixin):
    def get_processor(self, memory_db: duckdb.DuckDBPyConnection) -> Step4ValhallaProcessor:
        return Step4ValhallaProcessor(memory_db)

    def get_multithread_tasks(self) -> List[Any]:
        return ["auto", "bicycle", "pedestrian"]

    def execute_multithread_worker(self, config: Dict[str, Any], task: Any) -> int:
        costing = str(task)
        with patch('requests.Session.post', side_effect=mock_valhalla_valid_response):
            conn = get_duckdb_connection(config, context_id=f"test4_{costing}")
            source_table = create_mock_places_for_valhalla(conn)
            processor = Step4ValhallaProcessor(conn)
            
            processor.process_isochrones(source_table, f"out_{costing}", costing, [5])
            res_query = conn.execute(f"SELECT COUNT(*) FROM out_{costing}").fetchone()
            count = res_query[0] if res_query else 0
            conn.close()
            return int(count)

    def get_blob_mock_table(self, conn: duckdb.DuckDBPyConnection) -> str:
        return create_mock_blob_places_for_valhalla(conn)

    def execute_blob_processing(self, processor: Step4ValhallaProcessor, table_name: str) -> None:
        with patch('requests.Session.post', side_effect=mock_valhalla_valid_response):
            processor.process_isochrones(table_name, "out_blob_mixin", "auto", [5])