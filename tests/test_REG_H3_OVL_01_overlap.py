# tests/test_REG_H3_OVL_01_overlap.py
# VERSION ID: TST43
import duckdb
import pytest
import shapely.geometry
import shapely.wkb
import h3
from core.logic_step_4 import Step4ValhallaProcessor

def test_REG_H3_OVL_01_polyfill_flattened(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-H3-OVL-01] Flattened Macro/Micro Strategy.
    Injects a deliberately thin polygon ("long-tail") crossing the border of a cell 
    without covering its centroid. Validates that the cell is perfectly captured (100% recall)
    via the native flattened polyfill UDF.
    """
    # 1. Instantiate to register the core UDFs
    processor = Step4ValhallaProcessor(memory_db, api_url="http://mock")
    
    # 2. Pick a reference cell at Res 8 (Uccle, Brussels)
    ref_lat, ref_lng = 50.8, 4.3
    cell_hex = h3.latlng_to_cell(ref_lat, ref_lng, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(ref_lat, ref_lng, 8)
    cell_int = int(cell_hex, 16)
    
    # 3. Get its exact topological boundary
    boundary = h3.cell_to_boundary(cell_hex) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(cell_hex)
    
    # 4. Build a thin tail polygon on one of the edges (excluding the center)
    pt1 = boundary[0] # (lat, lng)
    pt2 = boundary[1]
    
    # Shapely requires (lng, lat) for WGS84 construction
    line = shapely.geometry.LineString([(pt1[1], pt1[0]), (pt2[1], pt2[0])])
    thin_poly = line.buffer(0.0001) # Very thin polygon directly on the edge
    thin_wkb = shapely.wkb.dumps(thin_poly)
    
    # 5. Insert into DuckDB and execute the Coverage Matrix UDF directly
    memory_db.execute(
        "CREATE TEMP TABLE mock_tail AS SELECT ST_GeomFromWKB(?) AS geom", 
        [thin_wkb]
    )
    
    res = memory_db.execute(
        "SELECT h3_polyfill_udf(ST_AsWKB(geom), 8) FROM mock_tail"
    ).fetchone()
    
    assert res is not None, "UDF evaluation failed and returned None."
    cells = res[0]
    
    # 6. Assertions [REG-H3-OVL-01]
    assert cell_int in cells, "[REG-H3-OVL-01] Flattened Polyfill Violation: Thin tail polygon missed its host cell entirely."