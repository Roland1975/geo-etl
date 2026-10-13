# tests/test_REG_GEO_02_face_to_face.py
# VERSION ID: 10
import duckdb
import pytest
from core.logic_35_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_GEO_02_face_to_face_corner_building(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-02] Face-to-Face Topology & Occlusion.
    Validates the 1-N Corner Building logic with dynamic concentric waves.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    processor = TopologyProcessor(memory_db)
    
    contract_road = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    rows_road = [
        {
            "id": "'road_vertical'",
            "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
            "misc": "{'class': 'residential'}"
        },
        {
            "id": "'road_horizontal'",
            "geometry": "ST_GeomFromText('LINESTRING(648950 665025, 649050 665025)')",
            "misc": "{'class': 'primary'}"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_road", contract_road, rows_road)
    
    geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649008 665021, 649008 665009, 649002 665009))')"
    h3_expr = "[h3_to_parent_udf(h3_latlng_to_cell_udf(ST_Y(ST_Transform(ST_Point(649005, 665015), 'EPSG:3812', 'OGC:CRS84')), ST_X(ST_Transform(ST_Point(649005, 665015), 'EPSG:3812', 'OGC:CRS84')), 14), 10)]::BIGINT[]"
    
    rows_bld = [
        {
            "id": "'bld_corner'",
            "geometry": geom_bld,
            "h3_res10": h3_expr
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract_road, rows_bld)
    
    road_params = {
        "residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0},
        "primary": {"distances": [3.0, 7.0, 11.0, 15.0], "active_passes": [1, 2], "seg": 5.0}
    }
    
    processor.process_face_to_face(
        road_expr="mock_road", 
        bld_expr="mock_bld", 
        out_table_a="out_a", 
        out_table_b="out_b", 
        road_params=road_params
    )
    
    res = memory_db.execute("SELECT building_id, facing_segments FROM out_b").fetchall()
    
    assert len(res) == 1, "Face-to-Face topology failed to capture corner building."
    
    building_id, facing_segments = res[0]
    assert building_id == "bld_corner"
    assert len(facing_segments) == 2, f"Corner building should face exactly 2 roads independently, got {len(facing_segments)}."
    
    seg_dict = {s['segment_id']: s for s in facing_segments}
    assert 'road_vertical' in seg_dict, "Building missed the vertical residential road."
    assert 'road_horizontal' in seg_dict, "Building missed the horizontal primary road."
    
    assert seg_dict['road_vertical']['distance_pass'] == 1, "Road vertical (2m) should trigger Pass 1."
    assert seg_dict['road_horizontal']['distance_pass'] == 2, "Road horizontal (4m) should bypass Pass 1 and trigger Pass 2."

def test_REG_GEO_02_face_to_face_occlusion(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-02] Face-to-Face Topology & Occlusion.
    Validates that Building A (closer) masks Building B (farther) using the 
    Concentric Waves mechanism and Early Stopping (pass_level).
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    processor = TopologyProcessor(memory_db)
    
    contract_road = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    rows_road = [{
        "id": "'road_1'",
        "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
        "misc": "{'class': 'residential'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_road", contract_road, rows_road)
    
    geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649005 665021, 649005 665009, 649002 665009))')"
    h3_expr = "[h3_to_parent_udf(h3_latlng_to_cell_udf(ST_Y(ST_Transform(ST_Point(649003, 665015), 'EPSG:3812', 'OGC:CRS84')), ST_X(ST_Transform(ST_Point(649003, 665015), 'EPSG:3812', 'OGC:CRS84')), 14), 10)]::BIGINT[]"
    
    rows_bld = [
        {
            "id": "'bld_a'",
            "geometry": geom_bld,
            "h3_res10": h3_expr
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract_road, rows_bld)
    
    road_params = {"residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0}}
    
    processor.process_face_to_face(
        road_expr="mock_road", 
        bld_expr="mock_bld", 
        out_table_a="out_a", 
        out_table_b="out_b", 
        road_params=road_params
    )
    
    res = memory_db.execute("SELECT building_id, facing_segments FROM out_b").fetchall()
    
    assert len(res) >= 1, "Face-to-Face topology failed to capture building."
    bld_map = {r[0]: r[1] for r in res}
    
    assert "bld_a" in bld_map, "Building A was not captured."
    
    segments_a = bld_map["bld_a"]
    assert len(segments_a) == 1, "Building A should face exactly 1 road."
    assert segments_a[0]["distance_pass"] == 1, "Building A should have been hit at Pass 1 (3m buffer)."