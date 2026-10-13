# tests/test_REG_VAL_02_reprojection.py
# VERSION ID: 08
import duckdb
import pytest
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_02_reprojection(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-02] Isochrone Reprojection.
    Ensures Valhalla WGS84 outputs are forcibly reprojected to EPSG:3812 on the geom_valhalla field.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins")
    
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    
    processor = ValhallaRoutingProcessor(memory_db, config=config_mock)
    processor.process_isochrones(table_name, "out_iso", {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10})
    
    res = memory_db.execute("SELECT ST_XMin(geom_valhalla::GEOMETRY) FROM out_iso").fetchone()
    xmin = float(res[0]) if res and res[0] is not None else 0.0
    
    assert xmin > 600000, "[REG-VAL-02] Reprojection Failure: Valhalla output was not successfully transformed to EPSG:3812."