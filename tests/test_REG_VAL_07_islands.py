# tests/test_REG_VAL_07_islands.py
# VERSION ID: 05
import duckdb
import pytest
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_true(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Positive Case (Is an Island).
    """
    coords = [[[4.3400, 50.8000], [4.3401, 50.8000], [4.3401, 50.8001], [4.3400, 50.8001], [4.3400, 50.8000]]]
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)

    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins_tiny")

    config = get_mock_config()
    config["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    config["alias_25__build_isochrones.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = ValhallaRoutingProcessor(memory_db, config=config)
    processor.process_isochrones(table_name, "out_iso_tiny", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})

    res = memory_db.execute("SELECT is_island FROM out_iso_tiny LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is True, "[REG-VAL-07] Island Detection Violation: Le micro-polygone n'a pas été flaggué comme Island."

@patch('requests.Session.post')
def test_REG_VAL_07_island_detection_false(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-07] Topological Island Detection - Negative Case (Valid Network).
    """
    coords = [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]]
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)

    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins_large")

    config = get_mock_config()
    config["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    config["alias_25__build_isochrones.island_area_ratio_thresholds"] = {"auto": 0.005}

    processor = ValhallaRoutingProcessor(memory_db, config=config)
    processor.process_isochrones(table_name, "out_iso_large", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})

    res = memory_db.execute("SELECT is_island FROM out_iso_large LIMIT 1").fetchone()
    assert res is not None, "La table de sortie est vide."
    assert res[0] is False, "[REG-VAL-07] Island Detection Violation: Le polygone normal a été faussement flaggué comme Island."