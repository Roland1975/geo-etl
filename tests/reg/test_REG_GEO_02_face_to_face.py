# tests/reg/test_REG_GEO_02_face_to_face.py
# VERSION ID: 16

import duckdb
from core.logic_topology_face_to_face import TopologyProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


def test_REG_GEO_02_face_to_face_corner_building(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-02] & [REG-GEO-04] Face-to-Face Topology & Occlusion on Clipped H3 Fragments.
    Validates the 1-N Corner Building logic with dynamic concentric waves, H3 Res 9 EQUI-JOIN,
    and canonical parent UUID extraction from fragmented H3 IDs (<uuid>_<h3_hex>_<idx>).
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    processor = TopologyProcessor(memory_db)

    contract_road = ParquetContractValidator.get_master_schema_contract([9], include_siblings=True)
    rows_road = [
        {
            "id": "'08b12ae0-635e-49bc-a2d9-cf3b1dc97424_891fa44f413ffff_1'",
            "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
            "misc": "{'class': 'residential'}"
        },
        {
            "id": "'19c23bf1-746f-49bc-a2d9-cf3b1dc97425_891fa44f413ffff_1'",
            "geometry": "ST_GeomFromText('LINESTRING(648950 665025, 649050 665025)')",
            "misc": "{'class': 'primary'}"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_road", contract_road, rows_road)

    geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649008 665021, 649008 665009, 649002 665009))')"
    h3_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform({geom_bld}, 'EPSG:3812', 'OGC:CRS84', true)), 9)::BIGINT[]"

    rows_bld = [
        {
            "id": "'88e58876-84c3-4062-a479-e3b834307f7c_891fa44f413ffff_1'",
            "entity_id": "'88e58876-84c3-4062-a479-e3b834307f7c_891fa44f413ffff_1'",
            "geometry": geom_bld,
            "h3_res9": h3_expr
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract_road, rows_bld)

    road_params = {
        "residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0},
        "primary": {"distances": [3.0, 7.0, 11.0, 15.0], "active_passes": [1, 2], "seg": 5.0}
    }

    try:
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
        assert building_id == "88e58876-84c3-4062-a479-e3b834307f7c"
        assert len(facing_segments) == 2, f"Corner building should face exactly 2 roads independently, got {len(facing_segments)}."

        seg_dict = {s["segment_id"]: s for s in facing_segments}
        assert "08b12ae0-635e-49bc-a2d9-cf3b1dc97424" in seg_dict, "Building missed the vertical residential road parent ID."
        assert "19c23bf1-746f-49bc-a2d9-cf3b1dc97425" in seg_dict, "Building missed the horizontal primary road parent ID."

        assert seg_dict["08b12ae0-635e-49bc-a2d9-cf3b1dc97424"]["distance_pass"] == 1
        assert seg_dict["19c23bf1-746f-49bc-a2d9-cf3b1dc97425"]["distance_pass"] == 2
    finally:
        processor.cleanup()


def test_REG_GEO_02_face_to_face_occlusion(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-02] Face-to-Face Topology & Occlusion.
    Validates that Building A (closer) is captured at Pass 1 using lateral offset waves.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    processor = TopologyProcessor(memory_db)

    contract_road = ParquetContractValidator.get_master_schema_contract([9], include_siblings=True)
    rows_road = [{
        "id": "'road_1'",
        "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
        "misc": "{'class': 'residential'}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_road", contract_road, rows_road)

    geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649005 665021, 649005 665009, 649002 665009))')"
    h3_expr = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform({geom_bld}, 'EPSG:3812', 'OGC:CRS84', true)), 9)::BIGINT[]"

    rows_bld = [{"id": "'bld_a'", "geometry": geom_bld, "h3_res9": h3_expr}]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract_road, rows_bld)

    road_params = {"residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0}}

    try:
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
        assert len(bld_map["bld_a"]) == 1 and bld_map["bld_a"][0]["distance_pass"] == 1
    finally:
        processor.cleanup()


def test_REG_GEO_02_flat_cap_no_longitudinal_overshoot_and_parent_merge(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-02] Validates that:
    1. A parent road split into 2 H3 fragments is reconstituted via ST_LineMerge(ST_Union_Agg(geometry)).
    2. Flat-cap lateral offset curves capture a building 10m laterally (`bld_lateral`)
       but NEVER capture a building 10m in the longitudinal extension past the end of the street (`bld_longitudinal`).
    """
    processor = TopologyProcessor(memory_db)
    contract = ParquetContractValidator.get_master_schema_contract([9], include_siblings=True)

    rows_road = [
        {
            "id": "'road_main_891fa44f413ffff_1'",
            "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665025)')",
            "misc": "{'class': 'residential'}"
        },
        {
            "id": "'road_main_891fa44f417ffff_1'",
            "geometry": "ST_GeomFromText('LINESTRING(649000 665025, 649000 665050)')",
            "misc": "{'class': 'residential'}"
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_split_road", contract, rows_road)

    geom_lat = "ST_GeomFromText('POLYGON((649008 665020, 649008 665030, 649012 665030, 649012 665020, 649008 665020))')"
    geom_lon = "ST_GeomFromText('POLYGON((648998 665058, 648998 665062, 649002 665062, 649002 665058, 648998 665058))')"
    h3_lat = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform({geom_lat}, 'EPSG:3812', 'OGC:CRS84', true)), 9)::BIGINT[]"
    h3_lon = f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform({geom_lon}, 'EPSG:3812', 'OGC:CRS84', true)), 9)::BIGINT[]"

    rows_bld = [
        {"id": "'bld_lateral'", "geometry": geom_lat, "h3_res9": h3_lat},
        {"id": "'bld_longitudinal'", "geometry": geom_lon, "h3_res9": h3_lon},
    ]
    ContractMockBuilder.create_table(memory_db, "mock_cap_blds", contract, rows_bld)

    try:
        processor.process_face_to_face(
            road_expr="mock_split_road",
            bld_expr="mock_cap_blds",
            out_table_a="out_cap_a",
            out_table_b="out_cap_b",
            road_params={"residential": {"distances": [10.0], "active_passes": [1], "seg": 5.0}}
        )
        res = {r[0]: r[1] for r in memory_db.execute("SELECT building_id, facing_segments FROM out_cap_b").fetchall()}
        assert "bld_lateral" in res, "[REG-GEO-02] Lateral building at 10m was not captured."
        assert res["bld_lateral"][0]["segment_id"] == "road_main"
        assert "bld_longitudinal" not in res, "[REG-GEO-02] CAP_ROUND overshoot: Longitudinal building past street end was falsely captured!"
    finally:
        processor.cleanup()