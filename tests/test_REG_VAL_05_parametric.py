# tests/test_REG_VAL_05_parametric.py
# VERSION ID: 06
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_05_parametric_exact_centroids(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-05] Parametric Routing Profiles & Exact Centroids.
    Validates that the Valhalla API is hit with the absolute mathematical centroid (Res 15) 
    injected by the Origin Preparator.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    
    cell_hex = h3.latlng_to_cell(50.8, 4.34, 15) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 15)
    cell_int = int(cell_hex, 16)
    
    table_name = ValhallaMockFactory.create_mock_routing_origins(
        memory_db, "mock_origins", h3_res15=cell_int
    )
    
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    
    processor = ValhallaRoutingProcessor(memory_db, config=config_mock)
    
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso", 
        profile={"mode": "auto", "contour": 10, "origin_res": 10, "target_res": 10, "speed_factor": 1.2}
    )
    
    assert mock_post.call_count == 1, "Valhalla API was never called."
    payload = mock_post.call_args[1]['json']
    req_lat = payload["locations"][0]["lat"]
    req_lon = payload["locations"][0]["lon"]
    
    assert "costing_options" in payload, "[REG-VAL-05] Payload violation: costing_options missing."
    assert payload["costing_options"]["auto"].get("speed_factor") == 1.2, "[REG-VAL-05] Payload violation: speed_factor not dynamically injected."
    
    h3_center_lat, h3_center_lon = h3.cell_to_latlng(cell_hex) if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(cell_hex)
    
    assert round(req_lon, 5) == round(h3_center_lon, 5), "[REG-VAL-05] Origin Violation: Must be exact H3 Res 15 mathematical center."
    assert round(req_lat, 5) == round(h3_center_lat, 5), "[REG-VAL-05] Origin Violation: Must be exact H3 Res 15 mathematical center."