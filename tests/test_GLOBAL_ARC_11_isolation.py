# tests/test_GLOBAL_ARC_11_isolation.py
# VERSION ID: 02
import pytest
import concurrent.futures
from typing import Any
from unittest.mock import patch, MagicMock
from core.engine import get_duckdb_connection
from core.logic_step_1 import Step1Processor
from core.logic_step_2 import Step2Processor
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def worker_step1(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_1_{task_id}")
    try:
        table = f"in_1_{task_id}"
        contract_0 = {
            'id': 'VARCHAR', 'geometry': 'GEOMETRY', 'theme': 'VARCHAR', 'type': 'VARCHAR',
            'version': 'INTEGER', 'bbox': 'STRUCT(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE)',
            'update_time': 'VARCHAR', 'misc': 'STRUCT'
        }
        rows = [{
            "id": "'id1'", 
            "geometry": "ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.801, 4.301 50.801, 4.301 50.8, 4.3 50.8))')", 
            "theme": "'t'", "type": "'t'", 
            "bbox": "{'xmin': 4.3, 'ymin': 50.8, 'xmax': 4.31, 'ymax': 50.81}"
        }]
        ContractMockBuilder.create_table(conn, table, contract_0, rows)
        
        proc = Step1Processor(conn, [4.3, 50.8, 4.31, 50.81], [10], 5.0)
        proc.process_feature(table, f"out_1_{task_id}", "t", "t")
        res = conn.execute(f"SELECT COUNT(*) FROM out_1_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()

def worker_step2(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_2_{task_id}")
    try:
        table = f"in_2_{task_id}"
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'id1'", 
            "geometry": "ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649010 665000, 649000 665000))')", 
            "theme": "'t'", "type": "'t'", 
            "misc": "{'class': 'test', 'confidence': 0.9}", 
            "qgis_misc_str": "'{\"class\": \"test\"}'"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        
        proc = Step2Processor(conn)
        proc.process_feature(table, f"out_2_{task_id}", "t", "t", ["test"], 0.8)
        res = conn.execute(f"SELECT COUNT(*) FROM out_2_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()

def worker_step4(config: Any, task_id: str) -> int:
    conn = get_duckdb_connection(config, f"ctx_4_{task_id}")
    try:
        table = f"mock_places_isolation_{task_id}"
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
        rows = [{
            "id": "'id1'", 
            "theme": "'transportation'", "type": "'segment'", 
            "h3_res8": "[613046197090779135]::BIGINT[]", 
            "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
            "misc": "{'class': 'primary'}"
        }]
        ContractMockBuilder.create_table(conn, table, contract, rows)
        
        # [GLOBAL-ARC-11] Correctly injecting the strictly typed config down to the Processor
        proc = Step4ValhallaProcessor(conn, "http://mock:80", config=config)
        proc.process_isochrones(table, f"out_4_{task_id}", {"mode": "auto", "contour": 5, "origin_res": 8, "target_res": 9})
        res = conn.execute(f"SELECT COUNT(*) FROM out_4_{task_id}").fetchone()
        return res[0] if res else 0
    finally:
        conn.close()

PROCESSOR_WORKERS = [worker_step1, worker_step2, worker_step4]

@pytest.mark.parametrize("worker_func", PROCESSOR_WORKERS)
@patch('requests.Session.post')
def test_GLOBAL_ARC_11_multithread_isolation(mock_post: MagicMock, worker_func: Any) -> None:
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    config = get_mock_config()
    tasks = ["a", "b", "c"]
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(worker_func, config, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            assert future.result() >= 0