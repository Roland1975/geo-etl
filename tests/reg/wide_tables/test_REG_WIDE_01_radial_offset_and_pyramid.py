# tests/reg/wide_tables/test_REG_WIDE_01_radial_offset_and_pyramid.py

import math
from typing import Any, Dict, List
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    export_tier_border_parquets,
    finalize_tier_border_parquets,
    format_h3_res6_v3_partition_filename,
    get_stage_run_dir,
    resolve_valhalla_v3_cache_paths,
)
from executors.exec_build_wide_feature_table_res12 import run as run_build_wide_feature_table_res12
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01RadialOffsetAndPyramid(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-25], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Validates Stage 52 h3_res6_v3 pyramid, radial offset, disjoint origin_h3 tier batching, and ZSTD border streaming.
    """

    def test_REG_WIDE_01_pyramid_consumption_and_signed_radial_offset(self) -> None:
        assert int(load_config(apply_override=False)["build_wide_feature_table_res12.tier_origin_batch_size"]) == 100000
        fn = WideFeatureTableRes12Processor._compute_continuous_bracket_time_scalar
        ow_f, min_r, max_d = float(self.config["backprop_tt_edges_res12.oneway_detour_factor"]), int(self.config["build_wide_feature_table_res12.radial_offset_min_origin_res"]), float(self.config["build_wide_feature_table_res12.radial_offset_max_delta_sec"])

        # 1. Exact discrete mask parity at Delta_p = 0, zero bias, directional sign, self-cell, auto-only oneway
        t_in = fn(2, 4, 300.0, 150.0, 300.0, 300.0, 0.0, 0.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)
        t_out_barrier = fn(4, 6, 100.0, 300.0, 450.0, 100.0, 0.0, 0.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)
        assert t_in <= 240.0 and 240.0 < t_out_barrier < 360.0
        t_zero = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 0.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        hex_dts = [fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 80.0 * math.cos(k * math.pi / 3.0), 80.0 * math.sin(k * math.pi / 3.0), "pedestrian", 9, 1.33, ow_f, min_r, max_d) - t_zero for k in range(6)]
        assert abs(sum(hex_dts) / 6.0) < 1e-9
        t_toward = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 100.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        t_away = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, -100.0, 0.0, "pedestrian", 9, 1.33, ow_f, min_r, max_d)
        assert t_toward < t_zero < t_away
        assert fn(0, 2, 10.0, 0.0, 100.0, 10.0, 0.0, 50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d) == -1000000.0
        assert fn(2, 4, 10.0, 100.0, 200.0, 10.0, 0.0, 50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d) == fn(2, 4, 10.0, 100.0, 200.0, 10.0, 0.0, -50.0, 0.0, "pedestrian", 10, 1.33, ow_f, min_r, max_d)
        v_auto = 9.70 / 1.30
        t_a_tw = fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, "auto", 9, v_auto, 1.35, min_r, max_d, is_oneway=False)
        t_a_ow = fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, "auto", 9, v_auto, 1.35, min_r, max_d, is_oneway=True)
        assert abs((t_a_ow - t_a_tw) - (0.35 * 100.0 / v_auto)) < 1e-9
        for non_auto, v_m in (("pedestrian", 1.33), ("bicycle", 4.50 / 1.25), ("transit", 1.33)):
            assert fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, non_auto, 9, v_m, ow_f, min_r, max_d, is_oneway=True) == fn(4, 6, 600.0, 300.0, 780.0, 600.0, 0.0, 100.0, 0.0, non_auto, 9, v_m, ow_f, min_r, max_d, is_oneway=False)

        # 2. Multi-batch ZSTD border streaming parity (3 disjoint batches incl. 1 empty batch) vs mono-batch
        b_mono_dir, b_multi_dir = self.tmp_path / "b_mono", self.tmp_path / "b_multi"
        b_mono_dir.mkdir(parents=True, exist_ok=True); b_multi_dir.mkdir(parents=True, exist_ok=True)
        self.given_table("tmp_wide12_tgt_single_agg", {"target_res": "SMALLINT", "target_h3": "BIGINT", "slug_idx": "SMALLINT", "cnt_weight": "INTEGER"}, [{"target_res": 9, "target_h3": t, "slug_idx": 0, "cnt_weight": 1} for t in (11, 12)])
        self.given_table("tmp_wide12_tgt_multi_ent", {"target_res": "SMALLINT", "target_h3": "BIGINT", "slug_idx": "SMALLINT", "entity_idx": "INTEGER", "entity_weight": "INTEGER"}, [{"target_res": 9, "target_h3": t, "slug_idx": 1, "entity_idx": 7, "entity_weight": 1} for t in (21, 22)])
        edge_schema = {"origin_h3": "BIGINT", "target_h3": "BIGINT", "t_hat_s": "DOUBLE", "ux": "DOUBLE", "uy": "DOUBLE"}
        b0_rows = [{"origin_h3": 100, "target_h3": 11, "t_hat_s": 880.0, "ux": 1.0, "uy": 0.0}, {"origin_h3": 100, "target_h3": 21, "t_hat_s": 885.0, "ux": 1.0, "uy": 0.0}]
        b2_rows = [{"origin_h3": 300, "target_h3": 12, "t_hat_s": 920.0, "ux": 0.0, "uy": 1.0}, {"origin_h3": 300, "target_h3": 22, "t_hat_s": 925.0, "ux": 0.0, "uy": 1.0}]
        self.given_table("tmp_wide12_tier_edges", edge_schema, b0_rows + b2_rows)
        m_mono = export_tier_border_parquets(self.db, b_mono_dir, 0, 9, [15], 90.0, 50_000)
        st: Dict[str, Any] = {}
        for batch_rows in (b0_rows, [], b2_rows):
            self.db.execute("DROP TABLE IF EXISTS tmp_wide12_tier_edges")
            self.given_table("tmp_wide12_tier_edges", edge_schema, batch_rows)
            export_tier_border_parquets(self.db, b_multi_dir, 0, 9, [15], 90.0, 50_000, stream_state=st)
        m_multi = finalize_tier_border_parquets(st)
        assert m_mono["has_border_single"] and m_multi["has_border_single"] and m_mono["has_border_multi"] and m_multi["has_border_multi"]
        assert (m_multi["single_min_o"], m_multi["single_max_o"]) == (100, 300) and (m_multi["multi_min_o"], m_multi["multi_max_o"]) == (100, 300)
        for p_key in ("single_path", "multi_path"):
            pq_m = pq.read_metadata(m_multi[p_key].as_posix())
            assert pq_m.row_group(0).column(0).compression.upper() == "ZSTD"
            o_vals = pq.read_table(m_multi[p_key].as_posix(), columns=["origin_h3"]).column("origin_h3").to_pylist()
            assert o_vals == sorted(o_vals)
            assert pq.read_table(m_mono[p_key].as_posix()).to_pylist() == pq.read_table(m_multi[p_key].as_posix()).to_pylist()
        for t_tmp in ("tmp_wide12_tgt_single_agg", "tmp_wide12_tgt_multi_ent", "tmp_wide12_tier_edges"):
            self.db.execute(f"DROP TABLE IF EXISTS {t_tmp}")

        # 3. End-to-end Stage 52 on real h3_res6_v3 pyramid: mono-batch vs multi-batch (tier_origin_batch_size=1) & Fail-Fast
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.valhalla_cache_dir"] = (self.tmp_path / "w12_v3_cache").as_posix()
        self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"] = True
        morph_dir, rout_dir = self.init_overture_v3_dirs("ov_w12_v3")
        run_dir, dirs = self.create_wide_stage_dirs("ISO_WIDE_PYRAMID_V3", ("build_daas_index_res12",))
        daas_dir = dirs["build_daas_index_res12"]

        _, _, c9_orig, c8_orig, _ = self.resolve_h3_hierarchy(50.812, 4.355)
        c7_orig, c6_orig = int(h3_int.cell_to_parent(c9_orig, 7)), int(h3_int.cell_to_parent(c9_orig, 6))
        children_12 = sorted(h3_int.cell_to_children(c9_orig, 12), key=lambda c: h3_int.cell_to_latlng(c)[1])
        c12_west, c12_east, c12_ow = int(children_12[0]), int(children_12[-1]), int(children_12[-2])
        assert len({c12_west, c12_east, c12_ow}) == 3 and {int(h3_int.cell_to_parent(c, 9)) for c in (c12_west, c12_east, c12_ow)} == {c9_orig}
        c9_r1_east = int(max(h3_int.grid_ring(c9_orig, 1), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c9_r2_east = int(max(h3_int.grid_ring(c9_orig, 2), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c9_r3_east = int(max(h3_int.grid_ring(c9_orig, 3), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c12_r2_east, c12_r3_east = int(h3_int.cell_to_center_child(c9_r2_east, 12)), int(h3_int.cell_to_center_child(c9_r3_east, 12))
        c8_r3_east = int(h3_int.cell_to_parent(c9_r3_east, 8))

        idx_rows: List[Dict[str, str]] = []
        omap_rows: List[Dict[str, str]] = []
        for c12_x, seg_id, flow_dir in ((c12_east, "seg_e", "TWOWAY"), (c12_west, "seg_w", "TWOWAY"), (c12_ow, "seg_ow", "ONEWAY_FWD")):
            lat_c, lon_c = h3_int.cell_to_latlng(c12_x)
            c11_x, c10_x = int(h3_int.cell_to_parent(c12_x, 11)), int(h3_int.cell_to_parent(c12_x, 10))
            m_hex = hex(c12_x)[2:]
            idx_rows.append({
                "magnet_id": f"'{m_hex}'", "h3_res12": f"{c12_x}::BIGINT", "h3_res11": f"{c11_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "anchor_res11_h3_res12": f"{c12_x}::BIGINT", "anchor_res9_h3_res12": f"{c12_x}::BIGINT",
                "div_hash_id": "42::BIGINT", "segment_id": f"'{seg_id}'", "road_class": "'secondary'", "road_subclass": "'street'",
                "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT",
                "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT",
                "geometry": f"ST_Multi(ST_Transform(ST_Point({lon_c}, {lat_c}), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')",
            })
            omap_rows.append({
                "h3_res12": f"{c12_x}::BIGINT", "origin_res11": f"{c11_x}::BIGINT", "anchor_res12": f"{c12_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "h3_res7": f"{c7_orig}::BIGINT", "h3_res6": f"{c6_orig}::BIGINT", "segment_id": f"'{seg_id}'", "flow_direction": f"'{flow_dir}'", "d_orig_offset_m": "0.0",
            })
        self.write_contract_parquet("mock_v3_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), idx_rows, daas_dir / "super_magnet_index.parquet")
        self.write_contract_parquet("mock_v3_omap", ParquetContractValidator().get_contract("ov_origin_res12_to_res11_map"), omap_rows, rout_dir / "ov_origin_res12_to_res11_map.parquet")

        c11_r2, c11_r3, c11_seed = int(h3_int.cell_to_parent(c12_r2_east, 11)), int(h3_int.cell_to_parent(c12_r3_east, 11)), int(h3_int.cell_to_parent(c12_east, 11))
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

        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        shared_p = v3_paths["shared_isochrones_dir"] / format_h3_res6_v3_partition_filename(f"{c6_orig:x}", "isochrones_shared", str(v3_paths["osm_graph_hash"]))
        transit_p = v3_paths["transit_isochrones_dir"] / format_h3_res6_v3_partition_filename(f"{c6_orig:x}", "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))
        shared_p.parent.mkdir(parents=True, exist_ok=True); transit_p.parent.mkdir(parents=True, exist_ok=True)
        u_r10 = sorted({int(h3_int.cell_to_parent(c, 10)) for c in (c12_east, c12_west, c12_ow)})
        pyr_ctr = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        shared_specs = [
            *((o10, 10, o10, 10, m, 2) for o10 in u_r10 for m in ("pedestrian", "bicycle")),
            (c9_orig, 9, c9_orig, 9, "pedestrian", 10), (c9_orig, 9, c9_r1_east, 9, "pedestrian", 10), (c9_orig, 9, c9_r3_east, 9, "pedestrian", 15),
            (c9_orig, 9, c9_orig, 9, "bicycle", 8), (c9_orig, 9, c9_r3_east, 9, "bicycle", 15),
            (c8_orig, 8, c9_orig, 9, "bicycle", 25), (c8_orig, 8, c9_r3_east, 9, "bicycle", 30),
            (c9_orig, 9, c9_orig, 9, "auto", 2), (c9_orig, 9, c9_r1_east, 9, "auto", 4), (c9_orig, 9, c9_r2_east, 9, "auto", 6), (c9_orig, 9, c9_r3_east, 9, "auto", 6),
            (c8_orig, 8, c9_orig, 9, "auto", 10), (c8_orig, 8, c9_r3_east, 9, "auto", 10),
            (c7_orig, 7, c8_orig, 8, "auto", 30), (c7_orig, 7, c8_r3_east, 8, "auto", 30),
        ]
        shared_rows = [{"origin_h3": f"{o}::BIGINT", "origin_res": f"{or_}::SMALLINT", "target_h3": f"{t}::BIGINT", "target_res": f"{tr}::SMALLINT", "mode": f"'{m}'", "min_contour_min": f"{c}::SMALLINT"} for o, or_, t, tr, m, c in shared_specs]
        transit_rows = [{"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{t}::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": f"{c}::SMALLINT"} for t, c in ((c9_orig, 10), (c9_r3_east, 15))]
        self.write_contract_parquet("mock_v3_shared", pyr_ctr, shared_rows, shared_p)
        self.write_contract_parquet("mock_v3_transit", pyr_ctr, transit_rows, transit_p)

        self.config["build_wide_feature_table_res12.tier_origin_batch_size"] = 100000
        run_build_wide_feature_table_res12(self.config, run_dir, "build_wide_feature_table_res12", {"build_daas_index_res12": daas_dir})
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_cnt, pq_bool = w12_dir / "wide_feature_count_res12.parquet", w12_dir / "wide_feature_bool_res12.parquet"
        assert "monotonicity_violations=0" in (w12_dir / "reports" / "01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")

        rows_by_c12 = {
            int(r[0]): r[1:]
            for r in self.db.execute(
                f"SELECT h3_res12, poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian_count, lu_park__park_15m_pedestrian_count, "
                f"poi_elementary_school__elementary_school_5m_auto_count, macro_cat_park_4m_pedestrian_count, macro_cat_park_30m_bicycle_count, "
                f"macro_cat_park_45m_transit_count, macro_cat_park_30m_auto_count FROM read_parquet('{pq_cnt.as_posix()}')"
            ).fetchall()
        }
        assert rows_by_c12[c12_east][0] == 1 and rows_by_c12[c12_ow][0] == 1 and rows_by_c12[c12_west][0] == 0
        assert rows_by_c12[c12_east][1] == 1 and rows_by_c12[c12_ow][1] == 1 and rows_by_c12[c12_west][1] == 1
        assert rows_by_c12[c12_east][2] == 1 and rows_by_c12[c12_ow][2] == 0 and rows_by_c12[c12_west][2] == 0
        assert rows_by_c12[c12_east][3:] == (1, 1, 1, 1)
        assert self.db.execute(f"SELECT is_poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian, is_poi_elementary_school__elementary_school_5m_auto FROM read_parquet('{pq_bool.as_posix()}') WHERE h3_res12 = {c12_west}").fetchone() == (False, False)

        # Bit-exact parity: multi-batch tier_origin_batch_size=1 vs mono-batch 100000 + Fail-Fast tier_origin_batch_size=0
        run_b1, _ = self.create_wide_stage_dirs("ISO_WIDE_PYRAMID_V3_B1", ("build_daas_index_res12",))
        self.config["build_wide_feature_table_res12.tier_origin_batch_size"] = 1
        run_build_wide_feature_table_res12(self.config, run_b1, "build_wide_feature_table_res12", {"build_daas_index_res12": daas_dir})
        w12_b1 = get_stage_run_dir(self.config, run_b1, "build_wide_feature_table_res12")
        assert "monotonicity_violations=0" in (w12_b1 / "reports" / "01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")
        for fn_pq in ("wide_feature_bool_res12.parquet", "wide_feature_count_res12.parquet"):
            pa_f, pb_f = (w12_dir / fn_pq).as_posix(), (w12_b1 / fn_pq).as_posix()
            diff_a = self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pa_f}') EXCEPT SELECT * FROM read_parquet('{pb_f}'))").fetchone()
            diff_b = self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pb_f}') EXCEPT SELECT * FROM read_parquet('{pa_f}'))").fetchone()
            assert diff_a is not None and diff_b is not None and diff_a[0] == 0 and diff_b[0] == 0

        self.config["build_wide_feature_table_res12.tier_origin_batch_size"] = 0
        run_bad, _ = self.create_wide_stage_dirs("ISO_WIDE_PYRAMID_V3_BAD", ("build_daas_index_res12",))
        with pytest.raises(ValueError, match=r"\[REG-WIDE-01\].*\[GLOBAL-ARC-25\]"):
            run_build_wide_feature_table_res12(self.config, run_bad, "build_wide_feature_table_res12", {"build_daas_index_res12": daas_dir})
