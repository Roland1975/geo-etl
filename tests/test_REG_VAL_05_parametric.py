# tests/test_REG_VAL_05_parametric.py
# VERSION ID: TST40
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
    Validates that the exact WGS84 native coordinate `origin_centroid` is extracted
    from the network and utilized as the Valhalla origin, bypassing H3 center approximation.
    """
    # Mock Valhalla Response (WGS84 Coordinates in GeoJSON Output)
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    # Insert a dummy road segment in EPSG:3812 (Belgian Lambert 2008)
    # X=649000, Y=665000 in EPSG:3812 corresponds approximately to WGS84 (Lng: 4.359..., Lat: 50.795...)
    memory_db.execute("CREATE TEMP TABLE mock_road AS SELECT 'road_1' AS id, 'transportation' as theme, 'segment' as type, ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649050 665050)')) AS geometry")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_auto", 
        costing="auto", 
        contour=10, 
        target_res=8
    )
    
    # 1. Verify Data Contract for origin_centroid
    res_schema = memory_db.execute("DESCRIBE out_iso_auto").fetchall()
    columns = {r[0]: r[1] for r in res_schema}
    assert "origin_centroid" in columns, "[REG-VAL-05] Contract Violation: 'origin_centroid' missing."
    assert columns["origin_centroid"] == "GEOMETRY", "[REG-VAL-05] Contract Violation: 'origin_centroid' must be GEOMETRY."
    
    # 2. Verify the native centroid was sent to Valhalla, not the generic H3 center
    res_val = memory_db.execute("SELECT ST_X(origin_centroid), ST_Y(origin_centroid), origin_h3 FROM out_iso_auto LIMIT 1").fetchone()
    assert res_val is not None, "Output table is empty. Isochrones were not generated."
    
    exact_lon, exact_lat, origin_h3 = res_val
    h3_hex = hex(origin_h3)[2:]
    h3_center_lat, h3_center_lon = h3.cell_to_latlng(h3_hex) if hasattr(h3, 'cell_to_latlng') else h3.h3_to_geo(h3_hex)
    
    # The physical segment point must be distinct from the mathematical H3 center of its host cell
    assert round(exact_lon, 5) != round(h3_center_lon, 5), "[REG-VAL-05] Origin logic violation: The origin sent to Valhalla appears to be the generic H3 center, not the native network centroid."
    assert round(exact_lat, 5) != round(h3_center_lat, 5), "[REG-VAL-05] Origin logic violation: The origin sent to Valhalla appears to be the generic H3 center, not the native network centroid."
    
    # 3. Ensure the exact coordinate was sent in the Valhalla POST payload via the mock
    payload = mock_post.call_args[1]['json']
    req_lat = payload["locations"][0]["lat"]
    req_lon = payload["locations"][0]["lon"]
    
    assert req_lat == exact_lat, "[REG-VAL-05] Payload violation: Valhalla 'lat' does not match the exact centroid."
    assert req_lon == exact_lon, "[REG-VAL-05] Payload violation: Valhalla 'lon' does not match the exact centroid."