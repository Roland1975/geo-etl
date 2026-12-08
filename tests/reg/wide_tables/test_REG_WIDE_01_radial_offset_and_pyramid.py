# tests/reg/wide_tables/test_REG_WIDE_01_radial_offset_and_pyramid.py

import math
from typing import Dict, List
import h3.api.basic_int as h3_int

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    format_h3_res6_v3_partition_filename,
    get_stage_run_dir,
    resolve_valhalla_v3_cache_paths,
)
from executors.exec_build_wide_feature_table_res12 import run as run_build_wide_feature_table_res12
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01RadialOffsetAndPyramid(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates Stage 52
    h3_res6_v3 pyramid consumption (Res 10/9/8/7), continuous bracket interpolation, zero-bias signed radial
    offset (-Delta_p . u_hat / v_eff), auto-only oneway_detour_factor, DISTINCT_ENTITY_ID across core+border,
    and strict inter-tier monotonicity.
    """

    def test_REG_WIDE_01_pyramid_consumption_and_signed_radial_offset(self) -> None:
        fn = WideFeatureTableRes12Processor._compute_continuous_bracket_time_scalar
        ow_f, min_r, max_d = float(self.config["backprop_tt_edges_res12.oneway_detour_factor"]), int(self.config["build_wide_feature_table_res12.radial_offset_min_origin_res"]), float(self.config["build_wide_feature_table_res12.radial_offset_max_delta_sec"])

        # 1. Exact discrete mask parity at Delta_p = 0 (0 barrier leakage for k >= 2)
        t_in = fn(2, 4, 300.0, 150.0, 300.0, 300.0, 0.0, 0.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)
        t_out_barrier = fn(4, 6, 100.0, 300.0, 450.0, 100.0, 0.0, 0.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)
        assert t_in <= 240.0 and t_out_barrier > 240.0 and t_out_barrier < 360.0

        # 2. Zero expectation bias across 6 symmetric hexagonal offsets
        t_zero = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 0.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        hex_dts = [
            fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 80.0 * math.cos(k * math.pi / 3.0), 80.0 * math.sin(k * math.pi / 3.0), "pedestrian", 9, 1.33, ow_f, min_r, max_d) - t_zero
            for k in range(6)
        ]
        assert abs(sum(hex_dts) / 6.0) < 1e-9

        # 3. Directional sign: moving toward target lowers time; moving opposite raises time
        t_toward = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 100.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        t_away = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, -100.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        assert t_toward < t_zero < t_away

        # 4. Degenerate self-cell (r_m < r_res) guarantees reflexive inclusion & zero radial offset
        assert fn(0, 2, 10.0, 0.0, 100.0, 10.0, 0.0, 50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d) == -1000000.0
        assert fn(2, 4, 10.0, 100.0, 200.0, 10.0, 0.0, 50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d) == fn(2, 4, 10.0, 100.0, 200.0, 10.0, 0.0, -50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)

        # 5. oneway_detour_factor applies exclusively to mode='auto' & is_oneway=True
        v_auto = 9.70 / 1.30
        t_a_tw = fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, "auto", 9, v_auto, 1.35, min_r, max_d, is_oneway=False)
        t_a_ow = fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, "auto", 9, v_auto, 1.35, min_r, max_d, is_oneway=True)
        assert abs((t_a_ow - t_a_tw) - (0.35 * 100.0 / v_auto)) < 1e-9
        for non_auto, v_m in (("pedestrian", 1.33), ("bicycle", 4.50 / 1.25), ("transit", 1.33)):
            assert fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, non_auto, 9, v_m, ow_f, min_r, max_d, is_oneway=True) == fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, non_auto, 9, v_m, ow_f, min_r, max_d, is_oneway=False)

        # 6. End-to-end Stage 52 on real h3_res6_v3 pyramid (shared_isochrones + transit_isochrones, Res 10/9/8/7)
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.valhalla_cache_dir"] = (self.tmp_path / "w12_v3_cache").as_posix()
        self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"] = True
        morph_dir, rout_dir = self.init_overture_v3_dirs("ov_w12_v3")
        run_dir, dirs = self.create_wide_stage_dirs("ISO_WIDE_PYRAMID_V3", ("build_daas_index_res12",))
        daas_dir = dirs["build_daas_index_res12"]

        c12_seed, _, c9_orig, c8_orig, _ = self.resolve_h3_hierarchy(50.812, 4.355)
        c7_orig = int(h3_int.cell_to_parent(c9_orig, 7))
        c6_orig = int(h3_int.cell_to_parent(c9_orig, 6))
        # Pick opposite East/West Res 12 children inside the SAME parent Res 9 cell (c9_orig)
        children_12 = sorted(h3_int.cell_to_children(c9_orig, 12), key=lambda c: h3_int.cell_to_latlng(c)[1])
        c12_west, c12_east, c12_ow = int(children_12[0]), int(children_12[-1]), int(children_12[-2])
        assert len({c12_west, c12_east, c12_ow}) == 3 and {int(h3_int.cell_to_parent(c, 9)) for c in (c12_west, c12_east, c12_ow)} == {c9_orig}

        # Pick collinear East targets at ring 1 (inner), ring 2 (mid), ring 3 (outer) in the same azimuthal sector
        c9_r1_east = int(max(h3_int.grid_ring(c9_orig, 1), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c9_r2_east = int(max(h3_int.grid_ring(c9_orig, 2), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c9_r3_east = int(max(h3_int.grid_ring(c9_orig, 3), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c12_r2_east, c12_r3_east = int(h3_int.cell_to_center_child(c9_r2_east, 12)), int(h3_int.cell_to_center_child(c9_r3_east, 12))
        c8_r3_east = int(h3_int.cell_to_parent(c9_r3_east, 8))

        def _pt3035(cell: int) -> str:
            lat_c, lon_c = h3_int.cell_to_latlng(cell)
            return f"ST_Multi(ST_Transform(ST_Point({lon_c}, {lat_c}), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"

        idx_rows: List[Dict[str, str]] = []
        omap_rows: List[Dict[str, str]] = []
        for c12_x, seg_id, flow_dir in ((c12_east, "seg_e", "TWOWAY"), (c12_west, "seg_w", "TWOWAY"), (c12_ow, "seg_ow", "ONEWAY_FWD")):
            c11_x, c10_x = int(h3_int.cell_to_parent(c12_x, 11)), int(h3_int.cell_to_parent(c12_x, 10))
            m_hex = hex(c12_x)[2:]
            idx_rows.append({
                "magnet_id": f"'{m_hex}'", "h3_res12": f"{c12_x}::BIGINT", "h3_res11": f"{c11_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "anchor_res11_h3_res12": f"{c12_x}::BIGINT", "anchor_res9_h3_res12": f"{c12_x}::BIGINT",
                "div_hash_id": "42::BIGINT", "segment_id": f"'{seg_id}'", "road_class": "'secondary'", "road_subclass": "'street'",
                "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT",
                "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT", "geometry": _pt3035(c12_x),
            })
            omap_rows.append({
                "h3_res12": f"{c12_x}::BIGINT", "origin_res11": f"{c11_x}::BIGINT", "anchor_res12": f"{c12_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "h3_res7": f"{c7_orig}::BIGINT", "h3_res6": f"{c6_orig}::BIGINT",
                "segment_id": f"'{seg_id}'", "flow_direction": f"'{flow_dir}'", "d_orig_offset_m": "0.0",
            })
        self.write_contract_parquet("mock_v3_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), idx_rows, daas_dir / "super_magnet_index.parquet")
        self.write_contract_parquet("mock_v3_omap", ParquetContractValidator().get_contract("ov_origin_res12_to_res11_map"), omap_rows, rout_dir / "ov_origin_res12_to_res11_map.parquet")

        # Entities:
        # - pharmacy_east at c9_r3_east (exact 15m pedestrian boundary -> reached by c12_east/c12_ow, missed by c12_west)
        # - school_auto_mid at c9_r2_east (interpolated ~315s in auto_r9 [4,6] -> reached by c12_east TWOWAY, missed by c12_ow ONEWAY & c12_west)
        # - park_span spanning BOTH c9_orig (core) and c9_r3_east (border) -> MUST count as 1 (0 core+border double-counting)
        c11_r2, c11_r3 = int(h3_int.cell_to_parent(c12_r2_east, 11)), int(h3_int.cell_to_parent(c12_r3_east, 11))
        c11_seed = int(h3_int.cell_to_parent(c12_east, 11))
        self.write_contract_parquet(
            "mock_v3_feat", ParquetContractValidator().get_contract("ov_super_magnet_features"),
            [
                {"entity_id": "'pharm_east'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{hex(c12_r3_east)[2:]}'", "magnet_ids": f"['{hex(c12_r3_east)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_r3_east}::BIGINT", "h3_res11": f"{c11_r3}::BIGINT", "h3_res9": f"{c9_r3_east}::BIGINT"},
                {"entity_id": "'school_auto_mid'", "entity_role": "'POI'", "primary_cat": "'elementary_school'", "secondary_cat": "'elementary_school'", "tuple_slug": "'poi_elementary_school__elementary_school'", "magnet_id": f"'{hex(c12_r2_east)[2:]}'", "magnet_ids": f"['{hex(c12_r2_east)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_r2_east}::BIGINT", "h3_res11": f"{c11_r2}::BIGINT", "h3_res9": f"{c9_r2_east}::BIGINT"},
                {"entity_id": "'park_span'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{hex(c12_east)[2:]}'", "magnet_ids": f"['{hex(c12_east)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_east}::BIGINT", "h3_res11": f"{c11_seed}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT"},
                {"entity_id": "'park_span'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{hex(c12_r3_east)[2:]}'", "magnet_ids": f"['{hex(c12_r3_east)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_r3_east}::BIGINT", "h3_res11": f"{c11_r3}::BIGINT", "h3_res9": f"{c9_r3_east}::BIGINT"},
            ],
            morph_dir / "ov_super_magnet_features.parquet",
        )

        # Build h3_res6_v3 pyramid partitions (shared_isochrones + transit_isochrones) across all 4 origin resolutions
        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        c6_hex = f"{c6_orig:x}"
        shared_p = v3_paths["shared_isochrones_dir"] / format_h3_res6_v3_partition_filename(c6_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))
        transit_p = v3_paths["transit_isochrones_dir"] / format_h3_res6_v3_partition_filename(c6_hex, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))
        shared_p.parent.mkdir(parents=True, exist_ok=True); transit_p.parent.mkdir(parents=True, exist_ok=True)
        u_r10 = sorted({int(h3_int.cell_to_parent(c, 10)) for c in (c12_east, c12_west, c12_ow)})
        pyr_ctr = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        shared_rows: List[Dict[str, str]] = [
            *(
                {"origin_h3": f"{o10}::BIGINT", "origin_res": "10::SMALLINT", "target_h3": f"{o10}::BIGINT", "target_res": "10::SMALLINT", "mode": f"'{m}'", "min_contour_min": "2::SMALLINT"}
                for o10 in u_r10 for m in ("pedestrian", "bicycle")
            ),
            # pedestrian_r9: c9_orig at 10m (self), c9_r1_east at 10m, c9_r3_east at 15m (outer edge -> t_hat_s = 900s!)
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'pedestrian'", "min_contour_min": "10::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r1_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'pedestrian'", "min_contour_min": "10::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'pedestrian'", "min_contour_min": "15::SMALLINT"},
            # bicycle_r9 & bicycle_r8_a
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'bicycle'", "min_contour_min": "8::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'bicycle'", "min_contour_min": "15::SMALLINT"},
            {"origin_h3": f"{c8_orig}::BIGINT", "origin_res": "8::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'bicycle'", "min_contour_min": "25::SMALLINT"},
            {"origin_h3": f"{c8_orig}::BIGINT", "origin_res": "8::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'bicycle'", "min_contour_min": "30::SMALLINT"},
            # auto_r9: c9_r1_east at 4m, c9_r2_east & c9_r3_east at 6m -> c9_r2_east interpolates at ~300..315s!
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "2::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r1_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "4::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r2_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "6::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "6::SMALLINT"},
            # auto_r8 & auto_r7
            {"origin_h3": f"{c8_orig}::BIGINT", "origin_res": "8::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "10::SMALLINT"},
            {"origin_h3": f"{c8_orig}::BIGINT", "origin_res": "8::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'auto'", "min_contour_min": "10::SMALLINT"},
            {"origin_h3": f"{c7_orig}::BIGINT", "origin_res": "7::SMALLINT", "target_h3": f"{c8_orig}::BIGINT", "target_res": "8::SMALLINT", "mode": "'auto'", "min_contour_min": "30::SMALLINT"},
            {"origin_h3": f"{c7_orig}::BIGINT", "origin_res": "7::SMALLINT", "target_h3": f"{c8_r3_east}::BIGINT", "target_res": "8::SMALLINT", "mode": "'auto'", "min_contour_min": "30::SMALLINT"},
        ]
        transit_rows: List[Dict[str, str]] = [
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_orig}::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": "10::SMALLINT"},
            {"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{c9_r3_east}::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": "15::SMALLINT"},
        ]
        self.write_contract_parquet("mock_v3_shared", pyr_ctr, shared_rows, shared_p)
        self.write_contract_parquet("mock_v3_transit", pyr_ctr, transit_rows, transit_p)

        run_build_wide_feature_table_res12(self.config, run_dir, "build_wide_feature_table_res12", {"build_daas_index_res12": daas_dir})
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_cnt = w12_dir / "wide_feature_count_res12.parquet"
        pq_bool = w12_dir / "wide_feature_bool_res12.parquet"
        rep_txt = (w12_dir / "reports" / "01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")
        assert "monotonicity_violations=0" in rep_txt

        # Verify intra-hexagon East vs West differentiation + DISTINCT_ENTITY_ID core+border + auto-only oneway
        rows_by_c12 = {
            int(r[0]): r[1:]
            for r in self.db.execute(
                f"SELECT h3_res12, poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian_count, "
                f"lu_park__park_15m_pedestrian_count, poi_elementary_school__elementary_school_5m_auto_count, "
                f"macro_cat_park_4m_pedestrian_count, macro_cat_park_30m_bicycle_count, "
                f"macro_cat_park_45m_transit_count, macro_cat_park_30m_auto_count "
                f"FROM read_parquet('{pq_cnt.as_posix()}')"
            ).fetchall()
        }
        # East & OW reach pharm_east at 15m pedestrian (oneway does NOT penalize pedestrian); West misses it!
        assert rows_by_c12[c12_east][0] == 1 and rows_by_c12[c12_ow][0] == 1 and rows_by_c12[c12_west][0] == 0
        # Multi-cell park_span (core + border) counts as EXACTLY 1 (zero double counting) on all 3 cells!
        assert rows_by_c12[c12_east][1] == 1 and rows_by_c12[c12_ow][1] == 1 and rows_by_c12[c12_west][1] == 1
        # Auto 5m interpolated [4,6]: TWOWAY c12_east reaches school_auto_mid; ONEWAY c12_ow and West miss it!
        assert rows_by_c12[c12_east][2] == 1 and rows_by_c12[c12_ow][2] == 0 and rows_by_c12[c12_west][2] == 0
        # All 4 pyramid origin resolutions (R10 walk 4m, R8 bike 30m, R9 transit 45m, R7 auto 30m) consumed!
        assert rows_by_c12[c12_east][3:] == (1, 1, 1, 1)
        # Bool / count parity 100%
        b_row = self.db.execute(
            f"SELECT is_poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian, is_poi_elementary_school__elementary_school_5m_auto "
            f"FROM read_parquet('{pq_bool.as_posix()}') WHERE h3_res12 = {c12_west}"
        ).fetchone()
        assert b_row == (False, False)
