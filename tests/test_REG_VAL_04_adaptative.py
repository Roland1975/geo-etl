# tests/test_REG_VAL_04_adaptative.py
# VERSION ID: 07
import duckdb
import pytest
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_04_strict_res10_schema(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-04] Strict Res 10 Schema & Single Geometric Mode.
    Validates that the Routing processor outputs strictly the Res 10 flattenned schema.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    table_name = ValhallaMockFactory.create_mock_routing_origins(memory_db, "mock_origins")
    
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    
    processor = ValhallaRoutingProcessor(memory_db, config=config_mock)
    
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso", 
        profile={"mode": "pedestrian", "contour": 5, "origin_res": 10, "target_res": 10}
    )
    
    res = memory_db.execute("DESCRIBE out_iso").fetchall()
    columns = [r[0] for r in res]
    
    assert "h3_cell_res10" in columns, "[REG-VAL-04] Schema Violation: Missing h3_cell_res10."
    assert "parent_h3_res9" in columns, "[REG-VAL-04] Schema Violation: Missing parent_h3_res9."
    assert "geom_valhalla" in columns, "[REG-VAL-04] Schema Violation: Missing geom_valhalla."
    assert "geom_h3_hull" in columns, "[REG-VAL-04] Schema Violation: Missing geom_h3_hull."