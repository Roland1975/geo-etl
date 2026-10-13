# tests/test_REG_H3_OVL_01_overlap.py
# VERSION ID: 05
import pytest
import duckdb
import h3
import shapely.geometry
import shapely.wkb
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.conftest import get_mock_config

def test_REG_H3_OVL_01_polyfill_flattened(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-H3-OVL-01] Flattened Macro/Micro Strategy.
    Injects a deliberately thin polygon ("long-tail") crossing the border of a cell
    without covering its centroid. Validates that the cell is perfectly captured (100% recall)
    via the native flattened polyfill UDF integrating Boundary Tracing.
    """
    config_mock = get_mock_config()
    config_mock["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"
    processor = ValhallaRoutingProcessor(memory_db, config=config_mock)
    
    ref_lat, ref_lng = 50.8, 4.3
    cell_hex = h3.latlng_to_cell(ref_lat, ref_lng, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(ref_lat, ref_lng, 8)
    cell_int = int(cell_hex, 16)
    
    boundary = h3.cell_to_boundary(cell_hex) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(cell_hex)
    
    pt1 = boundary[0]
    pt2 = boundary[1]
    
    line = shapely.geometry.LineString([(pt1[1], pt1[0]), (pt2[1], pt2[0])])
    # Buffer plus large (10m) pour garantir que la projection WGS84 ne l'écrase pas en LineString
    thin_poly = line.buffer(0.0001) 
    thin_wkb = shapely.wkb.dumps(thin_poly)
    
    res = memory_db.execute("SELECT h3_polyfill_udf(?, 8)", [thin_wkb]).fetchone()
    
    assert res is not None, "UDF evaluation failed and returned None."
    cells = res[0]
    
    assert cell_int in cells, "[REG-H3-OVL-01] Flattened Polyfill Violation: Thin tail polygon missed its host cell entirely."