# tests/reg/test_REG_WIDE_01_res10_res11.py
# VERSION ID: 04

import h3
import pytest

from config.settings import StrictConfig
from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from core.logic_wide_query import WideTableQueryEngine
from core.parquet_contracts import ParquetContractValidator
from core.utils_stats import get_theme_dimensions
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class TestRegWide01Res10Res11(BaseGeoETLTest):
    """
    [REG-WIDE-01], [GLOBAL-ARC-25], [GLOBAL-ARC-45], [GLOBAL-ARC-50] & [TOOL-STATS-01]
    End-to-End Validation of Stage 51 (Context Store Res 10 STRUCT & MAP),
    Stage 52 (Targeted Res 11 C++ Spatial Clipping & Wide Boolean Feature Table),
    WideTableQueryEngine (Isochrone, BBOX, WKT & SQL injection protection),
    Fail-Fast StrictConfig checks, and Stage 60/61 Multi-Factor Res 8 Cube integration.
    """

    def test_REG_WIDE_01_end_to_end_context_res10_wide_res11_query_and_cube(self) -> None:
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")

        raw_c10 = lat_fn(50.812, 4.355, 10)
        c10_int = raw_c10 if isinstance(raw_c10, int) else int(raw_c10, 16)
        raw_c9 = parent_fn(hex(c10_int)[2:], 9)
        c9_int = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c10_int)[2:], 8)
        c8_int = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        c9_hex = hex(c9_int)[2:]

        bld_parent_id = "88e58876-84c3-4062-a479-e3b834307f7c"
        bld_isolated_id = "99f69987-84c3-4062-a479-e3b834307f7c"
        bld_unclassified_id = "77d47765-84c3-4062-a479-e3b834307f7c"
        road_parent_id = "08b12ae0-635e-49bc-a2d9-cf3b1dc97424"

        poly_wkt_wgs84 = "POLYGON((4.353 50.811, 4.353 50.813, 4.357 50.813, 4.357 50.811, 4.353 50.811))"
        geom_3812_expr = f"ST_Multi(ST_Transform(ST_GeomFromText('{poly_wkt_wgs84}'), 'OGC:CRS84', 'EPSG:3812'))::GEOMETRY('EPSG:3812')"

        self.given_master_table(
            "mock_flt_bld",
            rows=[
                {
                    "id": f"'{bld_parent_id}_{c9_hex}_1'",
                    "entity_id": f"'{bld_parent_id}_{c9_hex}_1'",
                    "h3_cell": f"{c9_int}::BIGINT",
                    "geometry": geom_3812_expr,
                    "theme": "'buildings'",
                    "type": "'building'",
                    "misc": "{'subtype': 'residential', 'class': 'house'}",
                    "h3_res8": f"[{c8_int}]::BIGINT[]",
                    "h3_res9": f"[{c9_int}]::BIGINT[]",
                    "h3_res10": f"[{c10_int}]::BIGINT[]"
                },
                {
                    "id": f"'{bld_isolated_id}_{c9_hex}_1'",
                    "entity_id": f"'{bld_isolated_id}_{c9_hex}_1'",
                    "h3_cell": f"{c9_int}::BIGINT",
                    "geometry": geom_3812_expr,
                    "theme": "'buildings'",
                    "type": "'building'",
                    "misc": "{'subtype': 'commercial', 'class': 'retail'}",
                    "h3_res8": f"[{c8_int}]::BIGINT[]",
                    "h3_res9": f"[{c9_int}]::BIGINT[]",
                    "h3_res10": f"[{c10_int}]::BIGINT[]"
                },
                {
                    "id": f"'{bld_unclassified_id}_{c9_hex}_1'",
                    "entity_id": f"'{bld_unclassified_id}_{c9_hex}_1'",
                    "h3_cell": f"{c9_int}::BIGINT",
                    "geometry": geom_3812_expr,
                    "theme": "'buildings'",
                    "type": "'building'",
                    "misc": "{'subtype': NULL, 'class': NULL}",
                    "h3_res8": f"[{c8_int}]::BIGINT[]",
                    "h3_res9": f"[{c9_int}]::BIGINT[]",
                    "h3_res10": f"[{c10_int}]::BIGINT[]"
                }
            ],
            resolutions=[8, 9, 10],
            include_siblings=True
        )

        self.given_master_table(
            "mock_flt_road",
            rows=[{
                "id": f"'{road_parent_id}_{c9_hex}_1'",
                "entity_id": f"'{road_parent_id}_{c9_hex}_1'",
                "h3_cell": f"{c9_int}::BIGINT",
                "geometry": geom_3812_expr,
                "theme": "'transportation'",
                "type": "'segment'",
                "misc": "{'class': 'secondary', 'subclass': 'street'}",
                "h3_res8": f"[{c8_int}]::BIGINT[]",
                "h3_res9": f"[{c9_int}]::BIGINT[]",
                "h3_res10": f"[{c10_int}]::BIGINT[]"
            }],
            resolutions=[8, 9, 10],
            include_siblings=True
        )

        self.given_master_table(
            "mock_flt_route",
            rows=[{
                "id": f"'route_1_{c9_hex}_1'",
                "entity_id": "'route_1'",
                "h3_cell": f"{c9_int}::BIGINT",
                "geometry": geom_3812_expr,
                "theme": "'transit'",
                "type": "'route'",
                "misc": "{'operator': 'STIB', 'route_type': 'route_tram'}",
                "h3_res8": f"[{c8_int}]::BIGINT[]",
                "h3_res9": f"[{c9_int}]::BIGINT[]",
                "h3_res10": f"[{c10_int}]::BIGINT[]"
            }],
            resolutions=[8, 9, 10],
            include_siblings=True
        )

        self.given_master_table(
            "mock_flt_stop",
            rows=[{
                "id": f"'stop_1_{c9_hex}_1'",
                "entity_id": "'stop_1'",
                "h3_cell": f"{c9_int}::BIGINT",
                "geometry": geom_3812_expr,
                "theme": "'transit'",
                "type": "'stop'",
                "misc": "{'operator': 'STIB', 'route_type': 'stop_bus', 'route_types': ['stop_bus']}",
                "h3_res8": f"[{c8_int}]::BIGINT[]",
                "h3_res9": f"[{c9_int}]::BIGINT[]",
                "h3_res10": f"[{c10_int}]::BIGINT[]"
            }],
            resolutions=[8, 9, 10],
            include_siblings=True
        )

        contract_topo = ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store")
        self.given_table(
            "mock_topo_store",
            contract_topo,
            rows=[{
                "building_id": f"'{bld_parent_id}'",
                "facing_segments": f"[{{'segment_id': '{road_parent_id}', 'class': 'secondary', 'distance_pass': 2, 'anchor_h3_res14': 123::BIGINT}}]"
            }]
        )

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        self.given_table(
            "mock_fs_res9",
            contract_fs,
            rows=[{
                "h3_index": f"{c9_int}::BIGINT",
                "id": "'park_1_frag'",
                "entity_id": "'park_1'",
                "theme": "'base'",
                "type": "'land_use'",
                "primary_cat": "'park'",
                "secondary_cat": "'park'"
            }]
        )

        contract_poly = ParquetContractValidator.get_flat_h3_schema_contract()
        self.given_table(
            "mock_poly_ped_5",
            contract_poly,
            rows=[{
                "origin_h3_cell": f"{c9_int}::BIGINT",
                "costing": "'pedestrian'",
                "contour": "5",
                "isochrone_h3_cell": f"{c9_int}::BIGINT",
                "parent_h3_cell": f"{c8_int}::BIGINT"
            }]
        )

        flt_tables = {
            "buildings_building": "mock_flt_bld",
            "transportation_segment": "mock_flt_road",
            "transit_route": "mock_flt_route",
            "transit_stop": "mock_flt_stop"
        }

        proc_51 = ContextStoreRes10Processor(self.db, config=self.config)
        proc_51.process_context_store(
            flt_tables=flt_tables,
            topo_store_expr="mock_topo_store",
            fs_res9_expr="mock_fs_res9",
            polyfill_exprs={("pedestrian", 5): "mock_poly_ped_5"},
            output_table_name="out_ctx_res10"
        )

        run_dir = self.tmp_path / "data" / "runs" / "ISO_WIDE_TEST"
        flt_dir = get_stage_run_dir(self.config, run_dir, "filter_entity_store")
        topo_dir = get_stage_run_dir(self.config, run_dir, "topology_face_to_face")
        ctx10_dir = get_stage_run_dir(self.config, run_dir, "build_context_store_res10")
        flt_dir.mkdir(parents=True, exist_ok=True)
        topo_dir.mkdir(parents=True, exist_ok=True)
        ctx10_dir.mkdir(parents=True, exist_ok=True)

        self.db.execute(f"COPY mock_flt_bld TO '{(flt_dir / 'buildings_building_test_toi.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_topo_store TO '{(topo_dir / 'face_to_face_store_test_toi.parquet').as_posix()}' (FORMAT PARQUET)")

        pq_ctx = ctx10_dir / "context_store_res10_test_toi.parquet"
        self.db.execute(f"COPY out_ctx_res10 TO '{pq_ctx.as_posix()}' (FORMAT PARQUET)")

        contract_51 = ParquetContractValidator.get_context_store_res10_contract()
        assert ParquetContractValidator.validate_file(self.db, pq_ctx, contract_51, require_misc=False, rule_tag="[REG-WIDE-01]")

        row_51 = self.db.execute("""
            SELECT
                is_eligible_for_res11,
                building_type.has_bld_residential,
                building_type.has_bld_unclassified,
                topology_type.is_face_to_secondary,
                topology_type.is_facing_road_with_tram,
                topology_type.is_facing_road_with_bus,
                topology_type.has_pass_2,
                transportation_type.has_road_secondary,
                transportation_type.has_route_tram,
                transportation_type.has_stop_bus,
                map_extract(accessibility_flags, 'is_park_5_pedestrian')[1]
            FROM out_ctx_res10
        """).fetchone()
        assert row_51 == (True, True, True, True, True, True, True, True, True, True, True)

        proc_52 = WideFeatureTableRes11Processor(self.db, config=self.config)
        proc_52.process_wide_table(
            context_res10_expr="out_ctx_res10",
            flt_tables=flt_tables,
            topo_store_expr="mock_topo_store",
            output_table_name="out_wide_res11",
            only_eligible_res10_cells=True
        )

        wide11_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res11")
        wide11_dir.mkdir(parents=True, exist_ok=True)
        pq_wide = wide11_dir / "wide_feature_table_res11_test_toi.parquet"
        self.db.execute(f"COPY out_wide_res11 TO '{pq_wide.as_posix()}' (FORMAT PARQUET)")

        contract_52 = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        assert ParquetContractValidator.validate_file(self.db, pq_wide, contract_52, require_misc=False, rule_tag="[REG-WIDE-01]")
        self.assert_count("out_wide_res11", 7)

        query_engine = WideTableQueryEngine(self.db, config=self.config)
        iso_hits = query_engine.query_by_isochrone(
            wide_table_expr="out_wide_res11",
            polyfill_expr="mock_poly_ped_5",
            origin_h3_cell=c9_int,
            costing="pedestrian",
            contour=5,
            boolean_filters={
                "has_bld_residential": True,
                "has_bld_unclassified": True,
                "is_face_to_secondary": True,
                "is_facing_road_with_tram": True,
                "has_pass_2": True,
                "is_park_5_pedestrian": True
            }
        )
        assert iso_hits.num_rows == 7

        bbox_hits = query_engine.query_by_polygon(
            wide_table_expr="out_wide_res11",
            polygon_wkt_or_bbox=[4.350, 50.810, 4.360, 50.815],
            boolean_filters=["has_bld_residential", "has_bld_unclassified", "is_facing_road_with_bus"]
        )
        assert bbox_hits.num_rows == 7

        wkt_hits = query_engine.query_by_polygon(
            wide_table_expr="out_wide_res11",
            polygon_wkt_or_bbox=poly_wkt_wgs84,
            boolean_filters={"has_bld_residential": True}
        )
        assert wkt_hits.num_rows == 7

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon(
                wide_table_expr="out_wide_res11",
                polygon_wkt_or_bbox=poly_wkt_wgs84,
                boolean_filters={"has_bld_residential; DROP TABLE out_wide_res11": True}
            )

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon(
                wide_table_expr="out_wide_res11",
                polygon_wkt_or_bbox=poly_wkt_wgs84,
                boolean_filters=["1=1 OR has_bld_residential"]
            )

        self.config["global.export_parquet"] = True
        run_map_res8_cube(
            self.config,
            run_dir,
            "map_res8_cube",
            {
                "filter_entity_store": flt_dir,
                "topology_face_to_face": topo_dir,
                "build_context_store_res10": ctx10_dir,
                "build_wide_feature_table_res11": wide11_dir
            }
        )
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        cube_pq = cube_dir / "datamart_res8_cube_res9_test_toi.parquet"
        topo_cube_rows = self.db.execute(f"""
            SELECT dim_1, dim_3, dim_4, dim_5, n_obs, n_active
            FROM read_parquet('{cube_pq.as_posix()}')
            WHERE report_id = 'topology_face_to_face' AND stage_id = 'topology_face_to_face' AND h3_res = 9
            ORDER BY dim_1 ASC
        """).fetchall()
        assert topo_cube_rows == [
            ("<NULL>", "ISOLATED", "NONE", "0", 1, 0),
            ("commercial", "ISOLATED", "NONE", "0", 1, 0),
            ("residential", "secondary", "2", "1", 1, 1)
        ]

        wide_res_levels = [
            r[0] for r in self.db.execute(
                f"SELECT DISTINCT h3_res FROM read_parquet('{cube_pq.as_posix()}') "
                f"WHERE report_id = 'build_wide_feature_table_res11' ORDER BY h3_res"
            ).fetchall()
        ]
        assert wide_res_levels == [8, 9, 10, 11]

        self.db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_pq.as_posix()}')")
        hydrated_topo = hydrate_cartesian_cube_query(self.db, "topology_face_to_face", "topology_face_to_face", num_dims=5)
        for r in hydrated_topo:
            if r[2] == "ISOLATED":
                assert r[3] == "NONE" and r[4] == "0", f"Impossible ISOLATED Cartesian tuple survived: {r}"
            else:
                assert r[3] != "NONE" and r[4] != "0", f"Impossible non-ISOLATED Cartesian tuple survived: {r}"

        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        reports_dir = get_stage_run_dir(self.config, run_dir, "reduce_res8_reports")
        reduced_pq = reports_dir / "datamart_reduced_reports_res9_test_toi.parquet"
        assert reduced_pq.exists()
        wide11_reduced = self.db.execute(f"""
            SELECT n_obs, n_active, n_cells, min_val, max_val, avg_val, std_val, med_val, len(h3_cells)
            FROM read_parquet('{reduced_pq.as_posix()}')
            WHERE report_id = 'build_wide_feature_table_res11' AND h3_res = 11
        """).fetchone()
        assert wide11_reduced == (7, 7, 7, 1, 1, 1.0, 0.0, 1.0, 7)

        assert (reports_dir / "report_topology_face_to_face.txt").exists()
        assert (reports_dir / "report_build_context_store_res10.txt").exists()
        assert (reports_dir / "report_build_wide_feature_table_res11.txt").exists()

    def test_REG_WIDE_01_fail_fast_missing_config_keys(self) -> None:
        """
        [GLOBAL-ARC-25] Validates that missing mandatory keys in StrictConfig raise a Fail-Fast KeyError
        without falling back to hardcoded defaults.
        """
        incomplete_cfg = StrictConfig(self.config)
        del incomplete_cfg["build_context_store_res10.accessibility_targets"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*accessibility_targets"):
            ParquetContractValidator.get_accessibility_flag_columns(incomplete_cfg)

        incomplete_stats_cfg = StrictConfig(self.config)
        del incomplete_stats_cfg["global.cube_theme_dimensions"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*cube_theme_dimensions"):
            get_theme_dimensions(incomplete_stats_cfg)