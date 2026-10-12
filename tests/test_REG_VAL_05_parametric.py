# tests/test_REG_VAL_05_parametric.py
# VERSION ID: 03
import duckdb
import pytest
import h3
import json
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_05_parametric_exact_centroids_asymmetric(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-05] Parametric Routing Profiles & Centroid Origins.
    Validates the dual origin extraction methodology driven by Asymmetric Seeding.
    - Fast Tabular Mode: Validates the request is sent with the exact mathematical H3 center.
    - Dynamic Geometric Mode: Validates the request uses the exact network node coordinate, bypassing generic H3 centers.
    Also validates that dynamic routing options (e.g. speed_factor) are correctly injected.
    [GLOBAL-ARC-28] Utilizes ContractMockBuilder strictly via ValhallaMockFactory.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    
    # Using a known valid cell mapped approximately to Brussels (EPSG:3812)
    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    cell_int = int(cell_hex, 16)
    
    table_name = ValhallaMockFactory.create_mock_transportation_segment(
        memory_db, "mock_road", h3_res=8, h3_index=cell_int, include_siblings=True
    )
    
    processor = ValhallaRoutingProcessor(memory_db, api_url="http://mock", config=get_mock_config())
    
    # ==========================================
    # 1. TABULAR MODE TEST (Origin Res = 8)
    # ==========================================
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso_tabular", 
        profile={"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9, "speed_factor": 1.2}
    )
    
    assert mock_post.call_count == 1, "Valhalla API was never called for Tabular Mode."
    payload_tabular = mock_post.call_args[1]['json']
    req_lat_tab = payload_tabular["locations"][0]["lat"]
    req_lon_tab = payload_tabular["locations"][0]["lon"]
    
    # Verify dynamic speed modifiers were injected
    assert "costing_options" in payload_tabular, "[REG-VAL-05] Payload violation: costing_options missing."
    assert payload_tabular["costing_options"]["auto"].get("speed_factor") == 1.2, "[REG-VAL-05] Payload violation: speed_factor not dynamically injected."
    
    h3_center_lat_tab, h3_center_lon_tab = h3.cell_to_latlng(cell_hex) if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(cell_hex)
    
    # In Tabular Mode, the origin sent to Valhalla MUST perfectly match the H3 mathematical center
    assert round(req_lon_tab, 5) == round(h3_center_lon_tab, 5), "[REG-VAL-05] Tabular Mode Violation: Origin should be exact H3 mathematical center."
    assert round(req_lat_tab, 5) == round(h3_center_lat_tab, 5), "[REG-VAL-05] Tabular Mode Violation: Origin should be exact H3 mathematical center."

    mock_post.reset_mock()

    # ==========================================
    # 2. GEOMETRIC MODE TEST (Origin Res = 11)
    # ==========================================
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso_geometric", 
        profile={"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10}
    )

    assert mock_post.call_count > 0, "Valhalla API was never called for Geometric Mode."
    payload_geo = mock_post.call_args[1]['json']
    req_lat_geo = payload_geo["locations"][0]["lat"]
    req_lon_geo = payload_geo["locations"][0]["lon"]

    res_val = memory_db.execute("SELECT origin_h3 FROM out_iso_geometric LIMIT 1").fetchone()
    assert res_val is not None, "Output table is empty. Isochrones were not generated."
    
    origin_h3_geo = res_val[0]
    h3_hex_geo = hex(origin_h3_geo)[2:]
    h3_center_lat_geo, h3_center_lon_geo = h3.cell_to_latlng(h3_hex_geo) if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h3_hex_geo)

    # In Geometric Mode, the origin sent to Valhalla MUST NOT match the H3 mathematical center (it matches the actual densified network point)
    assert round(req_lon_geo, 5) != round(h3_center_lon_geo, 5), "[REG-VAL-05] Geometric Mode Violation: Origin should match network node, not the generic H3 center."
    assert round(req_lat_geo, 5) != round(h3_center_lat_geo, 5), "[REG-VAL-05] Geometric Mode Violation: Origin should match network node, not the generic H3 center."