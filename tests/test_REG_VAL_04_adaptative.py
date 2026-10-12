# tests/test_REG_VAL_04_adaptative.py
# VERSION ID: 05
import duckdb
import pytest
import h3
from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config
from tests.utils_mock import ValhallaMockFactory

@patch('requests.Session.post')
def test_REG_VAL_04_macro_micro_schema_and_asymmetric_seeding(mock_post: MagicMock, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-VAL-04] Asymmetric Seeding & Macro/Micro Separation.
    Validates that origins are seeded via Fast Tabular Mode if origin_res exists,
    or Geometric Densification if missing. Outputs must pivot between Macro (Res 9) 
    and Micro (Res 10) flattened structures.
    Ensures Dual Geometry attributes are successfully populated.
    """
    ValhallaMockFactory.setup_mock_valhalla_response(mock_post)
    
    # 613046197090779135 = approximate Brussels H3 cell at resolution 8
    table_name = ValhallaMockFactory.create_mock_transportation_segment(memory_db, "mock_road", h3_res=8, h3_index=613046197090779135, include_siblings=True)
    
    processor = ValhallaRoutingProcessor(memory_db, api_url="http://mock", config=get_mock_config())
    
    # 1. Test Micro Phase Output & Geometric Mode (Target Res: 10, Origin Res: 11)
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso_micro", 
        profile={"mode": "pedestrian", "contour": 5, "origin_res": 11, "target_res": 10}
    )
    
    res_micro = memory_db.execute("DESCRIBE out_iso_micro").fetchall()
    columns_micro = [r[0] for r in res_micro]
    
    assert "h3_cell_res10" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing h3_cell_res10."
    assert "parent_h3_res9" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing parent_h3_res9."
    assert "geom_valhalla" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing geom_valhalla."
    assert "geom_h3_hull" in columns_micro, "[REG-VAL-04] Micro Phase Schema Violation: Missing geom_h3_hull."
    
    origin_val_micro = memory_db.execute("SELECT origin_h3 FROM out_iso_micro LIMIT 1").fetchone()
    assert origin_val_micro is not None, "Failed to generate origin points for micro."
    actual_seed_res_micro = h3.get_resolution(hex(origin_val_micro[0])[2:])
    assert actual_seed_res_micro == 11, f"[REG-VAL-04] Seed Resolution Violation: Expected Res 11, got {actual_seed_res_micro}."
    
    # 2. Test Macro Phase Output & Tabular Mode (Target Res: 9, Origin Res: 8)
    processor.process_isochrones(
        source_expression=table_name, 
        output_table_name="out_iso_macro", 
        profile={"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9}
    )
    
    res_macro = memory_db.execute("DESCRIBE out_iso_macro").fetchall()
    columns_macro = [r[0] for r in res_macro]
    
    assert "h3_cell_res9" in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: Missing h3_cell_res9."
    assert "h3_cell_res10" not in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: h3_cell_res10 should not be present."
    assert "geom_valhalla" in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: Missing geom_valhalla."
    assert "geom_h3_hull" in columns_macro, "[REG-VAL-04] Macro Phase Schema Violation: Missing geom_h3_hull."
    
    origin_val_macro = memory_db.execute("SELECT origin_h3 FROM out_iso_macro LIMIT 1").fetchone()
    assert origin_val_macro is not None, "Failed to generate origin points for macro."
    actual_seed_res_macro = h3.get_resolution(hex(origin_val_macro[0])[2:])
    assert actual_seed_res_macro == 8, f"[REG-VAL-04] Seed Resolution Violation: Expected Res 8, got {actual_seed_res_macro}."