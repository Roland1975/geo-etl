# tests/test_REG_VAL_05_parametric.py
# VERSION ID: TST43
import duckdb
import pytest
import h3
import json
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_REG_VAL_05_parametric_exact_centroids(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-05] Parametric Routing Profiles & Exact Origins.
    Validates that the exact WGS84 native coordinate is extracted from the network
    and utilized as the Valhalla origin, bypassing H3 center approximation.
    Also validates that dynamic routing options (e.g. speed_factor) are correctly injected.
    """
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    memory_db.execute("CREATE TEMP TABLE mock_road AS SELECT 'road_1' AS id, 'transportation' as theme, 'segment' as type, ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)')) AS geometry, {'class': 'primary'} AS misc")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_auto", 
        profile={"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9, "speed_factor": 1.2}
    )
    
    # 1. Verify Valhalla was called and extracted the payload
    assert mock_post.call_count > 0, "Valhalla API was never called."
    payload = mock_post.call_args[1]['json']
    req_lat = payload["locations"][0]["lat"]
    req_lon = payload["locations"][0]["lon"]
    
    # 2. Verify dynamic speed modifiers were injected
    assert "costing_options" in payload, "[REG-VAL-05] Payload violation: costing_options missing."
    assert "auto" in payload["costing_options"], "[REG-VAL-05] Payload violation: auto options missing."
    assert payload["costing_options"]["auto"].get("speed_factor") == 1.2, "[REG-VAL-05] Payload violation: speed_factor not dynamically injected."
    
    # 3. Retrieve origin_h3 to compute its generic mathematical center
    res_val = memory_db.execute("SELECT origin_h3 FROM out_iso_auto LIMIT 1").fetchone()
    assert res_val is not None, "Output table is empty. Isochrones were not generated."
    
    origin_h3 = res_val[0]
    h3_hex = hex(origin_h3)[2:]
    h3_center_lat, h3_center_lon = h3.cell_to_latlng(h3_hex) if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h3_hex)
    
    # 4. Assert that the requested coordinate sent to Valhalla is NOT the generic H3 center
    assert round(req_lon, 5) != round(h3_center_lon, 5), "[REG-VAL-05] Origin logic violation: The origin sent to Valhalla matches the generic H3 center."
    assert round(req_lat, 5) != round(h3_center_lat, 5), "[REG-VAL-05] Origin logic violation: The origin sent to Valhalla matches the generic H3 center."