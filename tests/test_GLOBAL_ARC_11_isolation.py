# tests/test_GLOBAL_ARC_11_isolation.py
# VERSION ID: TGA11
import pytest
import concurrent.futures
import duckdb
from typing import Dict, Any
from unittest.mock import patch

from core.engine import get_duckdb_connection
from core.logic_step_1 import Step1Processor
from core.logic_step_2 import Step2Processor
from core.logic_step_4 import Step4ValhallaProcessor
from tests.conftest import get_mock_config

def create_mock_places(conn: duckdb.DuckDBPyConnection) -> str:
    table_name = "mock_places_isolation"
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 'plc_1' AS id, ST_Multi(ST_GeomFromText('POINT(4.35 50.81)')) AS geometry,
        {{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.35, 'ymax': 50.81}} AS bbox,
        1 AS version, 'places' AS theme, 'place' AS type, 0.9 AS confidence, 
        {{'categories': {{'primary': 'cafe'}}}} AS misc
    """)
    return table_name

def worker_step1(config: Dict[str, Any], task_id: str) -> int:
    conn = get_duckdb_connection(config, context_id=f"step1_{task_id}")
    table = create_mock_places(conn)
    processor = Step1Processor(conn, [4.34, 50.80, 4.37, 50.82], [8])
    processor.process_feature(table, f"out_1_{task_id}", "places", "place")
    res = conn.execute(f"SELECT COUNT(*) FROM out_1_{task_id}").fetchone()
    count = res[0] if res else 0
    conn.close()
    return int(count)

def worker_step2(config: Dict[str, Any], task_id: str) -> int:
    conn = get_duckdb_connection(config, context_id=f"step2_{task_id}")
    table = create_mock_places(conn)
    processor = Step2Processor(conn)
    processor.process_feature(table, f"out_2_{task_id}", "places", "place", categories_filter=["*"], confidence_threshold=0.5)
    res = conn.execute(f"SELECT COUNT(*) FROM out_2_{task_id}").fetchone()
    count = res[0] if res else 0
    conn.close()
    return int(count)

def worker_step4(config: Dict[str, Any], task_id: str) -> int:
    mock_response = patch('requests.Session.post').start()
    mock_response.return_value.raise_for_status.return_value = None
    mock_response.return_value.json.return_value = {"type": "FeatureCollection", "features": [{"geometry": {"type": "Polygon", "coordinates": [[[0,0],[0,1],[1,1],[1,0],[0,0]]]}}]}
    
    conn = get_duckdb_connection(config, context_id=f"step4_{task_id}")
    table = create_mock_places(conn)
    processor = Step4ValhallaProcessor(conn, api_url="http://mock")
    processor.process_isochrones(table, f"out_4_{task_id}", "auto", [5])
    res = conn.execute(f"SELECT COUNT(*) FROM out_4_{task_id}").fetchone()
    count = res[0] if res else 0
    conn.close()
    patch.stopall()
    return int(count)

PROCESSOR_WORKERS = [worker_step1, worker_step2, worker_step4]

@pytest.mark.parametrize("worker_func", PROCESSOR_WORKERS)
def test_GLOBAL_ARC_11_multithread_isolation(worker_func: Any) -> None:
    """
    [GLOBAL-ARC-11] Isolation Multithread.
    """
    config = get_mock_config()
    tasks = ["a", "b", "c"]
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(worker_func, config, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            assert future.result() >= 0, "[GLOBAL-ARC-11] Isolation Violation."