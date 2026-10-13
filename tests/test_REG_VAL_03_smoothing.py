# tests/test_REG_VAL_03_smoothing.py
# VERSION ID: 06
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
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins")
    
    mock_profiles = {"auto": {15: {"denoise": 0.8, "generalize": 500.0}}}
    
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    config_mock["alias_25__build_isochrones.isochrone_smoothing_profiles"] = mock_profiles
    
    processor = ValhallaRoutingProcessor(memory_db, config=config_mock)
    processor.process_isochrones(table_name, "out_smooth", {"mode": "auto", "contour": 15, "origin_res": 10, "target_res": 10})
    
    call_args = mock_post.call_args[1]['json']
    assert call_args['denoise'] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
    assert call_args['generalize'] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."