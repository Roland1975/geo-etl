# tests/test_REG_VAL_03_smoothing.py
# VERSION ID: 04
import duckdb
import pytest
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_03_smoothing_profiles(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-03] Dynamic smoothing.
    Ensures costing and contour bounds inject the correct generalization parameters.
    [GLOBAL-ARC-28] Utilizes ContractMockBuilder strictly via ValhallaMockFactory.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    table_name = ValhallaMockFactory.create_mock_transportation_segment(memory_db, "mock_poi", include_siblings=True)
    
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    processor = ValhallaRoutingProcessor(memory_db, api_url="http://mock", smoothing_profiles=mock_profiles, config=get_mock_config())
    processor.process_isochrones(table_name, "out_smooth", {"mode": "auto", "contour": 15, "origin_res": 8, "target_res": 9})
    
    call_args = mock_post.call_args[1]['json']
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."