# tests/test_REG_VAL_03_smoothing.py
# VERSION ID: 02
import duckdb
import pytest
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

@patch('requests.Session.post')
def test_REG_VAL_03_smoothing_profiles(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-03] Dynamic smoothing.
    Ensures costing and contour bounds inject the correct generalization parameters.
    [GLOBAL-ARC-28] Utilizes ContractMockBuilder strictly.
    """
    # Valid WGS84 to prevent PROJ Out-Of-Bounds timeouts
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    rows = [{
        "id": "'1'", "theme": "'transportation'", "type": "'segment'", 
        "h3_res8": "[613046197090779135]::BIGINT[]", 
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
        "misc": "{'class': 'primary'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_poi", contract, rows)
    
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", smoothing_profiles=mock_profiles, config=get_mock_config())
    processor.process_isochrones("mock_poi", "out_smooth", {"mode": "auto", "contour": 15, "origin_res": 8, "target_res": 9})
    
    call_args = mock_post.call_args[1]['json']
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."