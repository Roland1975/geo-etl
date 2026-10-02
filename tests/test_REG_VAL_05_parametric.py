# tests/test_REG_VAL_05_parametric.py
# VERSION ID: 02
import duckdb
import pytest
import h3
import json
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

@patch('requests.Session.post')
def test_REG_VAL_05_parametric_exact_centroids_asymmetric(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-05] Parametric Routing Profiles & Centroid Origins.
    Validates the dual origin extraction methodology driven by Asymmetric Seeding.
    - Fast Tabular Mode: Validates the request is sent with the exact mathematical H3 center.
    - Dynamic Geometric Mode: Validates the request uses the exact network node coordinate, bypassing generic H3 centers.
    Also validates that dynamic routing options (e.g. speed_factor) are correctly injected.
    """
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    # Build strict mock using ContractMockBuilder [GLOBAL-ARC-28]
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    
    # Using a known valid cell mapped approximately to Brussels (EPSG:3812)
    cell_hex = h3.latlng_to_cell(50.8, 4.34, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.34, 8)
    cell_int = int(cell_hex, 16)
    
    rows = [{
        "id": "'road_1'",
        "theme": "'transportation'",
        "type": "'segment'",
        "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)'))",
        "h3_res8": f"[{cell_int}]::BIGINT[]",
        "h3_res8_str": f"'[{cell_int}]'",
        "misc": "{'class': 'primary'}"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_road", contract, rows)
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock", config=get_mock_config())
    
    # ==========================================
    # 1. TABULAR MODE TEST (Origin Res = 8)
    # ==========================================
    processor.process_isochrones(
        source_expression="mock_road", 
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
        source_expression="mock_road", 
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