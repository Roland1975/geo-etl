# tests/test_REG_VAL_04_adaptative.py
# VERSION ID: TST43
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock
from core.logic_step_4 import Step4ValhallaProcessor

@patch('requests.Session.post')
def test_REG_VAL_04_macro_micro_schema(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-04] Macro/Micro Separation & Seed Resolution.
    Validates that origins are seeded at the strictly specified origin_res,
    and that the outputs correctly pivot between Macro (Res 9) and Micro (Res 10) flattened structures.
    """
    # Mock Valhalla Response
    mock_post.return_value.json.return_value = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]}}]
    }
    
    # Insert a dummy habitable road segment
    memory_db.execute("CREATE TEMP TABLE mock_road AS SELECT 'road_1' AS id, 'transportation' as theme, 'segment' as type, ST_Multi(ST_GeomFromText('LINESTRING(148000 169000, 148050 169050)')) AS geometry, {'class': 'primary'} AS misc")
    
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    # 1. Test Micro Phase Output (Target Res: 10, Origin Res: 11)
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_micro", 
        profile={"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10}
    )
    
    res_micro = memory_db.execute("DESCRIBE out_iso_micro").fetchall()
    columns_micro = [r[0] for r in res_micro]
    
    assert "h3_cell_res10" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing h3_cell_res10."
    assert "parent_h3_res9" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing parent_h3_res9."
    
    origin_val_micro = memory_db.execute("SELECT origin_h3 FROM out_iso_micro LIMIT 1").fetchone()
    assert origin_val_micro is not None, "Failed to generate origin points for micro."
    actual_seed_res_micro = h3.get_resolution(hex(origin_val_micro[0])[2:])
    assert actual_seed_res_micro == 11, f"[REG-VAL-04] Seed Resolution Violation: Expected Res 11, got {actual_seed_res_micro}."
    
    # 2. Test Macro Phase Output (Target Res: 9, Origin Res: 8)
    processor.process_isochrones(
        source_expression="mock_road", 
        output_table_name="out_iso_macro", 
        profile={"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9}
    )
    
    res_macro = memory_db.execute("DESCRIBE out_iso_macro").fetchall()
    columns_macro = [r[0] for r in res_macro]
    
    assert "h3_cell_res9" in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: Missing h3_cell_res9."
    assert "h3_cell_res10" not in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: h3_cell_res10 should not be present."
    
    origin_val_macro = memory_db.execute("SELECT origin_h3 FROM out_iso_macro LIMIT 1").fetchone()
    assert origin_val_macro is not None, "Failed to generate origin points for macro."
    actual_seed_res_macro = h3.get_resolution(hex(origin_val_macro[0])[2:])
    assert actual_seed_res_macro == 8, f"[REG-VAL-04] Seed Resolution Violation: Expected Res 8, got {actual_seed_res_macro}."