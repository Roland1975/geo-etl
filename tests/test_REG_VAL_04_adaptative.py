# tests/test_REG_VAL_04_adaptative.py
# VERSION ID: TST38
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_REG_VAL_04_adaptative_origin_resolution(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-04] Network-Centric & Adaptative Resolution.
    Validates that a single input road segment is correctly densified and dynamically
    mapped to the requested H3 target resolution for the Valhalla starting origin.
    """
    # Mock Valhalla Response
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    # Insert a dummy road segment
    memory_db.execute("CREATE TEMP TABLE mock_road AS SELECT 'road_1' AS id, 'transportation' as theme, 'segment' as type, ST_Multi(ST_GeomFromText('LINESTRING(148000 169000, 148050 169050)')) AS geometry")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    # 1. Test Pedestrian Mode (Target Res: 11)
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_ped", 
        costing="pedestrian", 
        contour=5, 
        target_res=11
    )
    
    res_ped = memory_db.execute("SELECT origin_h3 FROM out_iso_ped LIMIT 1").fetchone()
    assert res_ped is not None, "Failed to generate origin points for pedestrian."
    
    origin_hex_ped = hex(res_ped[0])[2:]
    actual_res_ped = h3.get_resolution(origin_hex_ped)
    assert actual_res_ped == 11, f"[REG-VAL-04] Adaptative Resolution Violation: Expected Res 11 for Pedestrian, got {actual_res_ped}."
    
    # 2. Test Auto Mode (Target Res: 8)
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_auto", 
        costing="auto", 
        contour=10, 
        target_res=8
    )
    
    res_auto = memory_db.execute("SELECT origin_h3 FROM out_iso_auto LIMIT 1").fetchone()
    assert res_auto is not None, "Failed to generate origin points for auto."
    
    origin_hex_auto = hex(res_auto[0])[2:]
    actual_res_auto = h3.get_resolution(origin_hex_auto)
    assert actual_res_auto == 8, f"[REG-VAL-04] Adaptative Resolution Violation: Expected Res 8 for Auto, got {actual_res_auto}."