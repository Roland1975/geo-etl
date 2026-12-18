# tests/reg/wide_tables/test_REG_WIDE_01_radial_offset_bounds_and_streaming.py

from typing import Dict, List
import h3.api.basic_int as h3_int
import numpy as np
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    compute_effective_radial_delta_max,
    export_tier_border_parquets,
    format_h3_res6_v3_partition_filename,
    query_tier_border_window_deltas,
    resolve_valhalla_v3_cache_paths,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01RadialOffsetBoundsAndStreaming(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01], [GLOBAL-ARC-28], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates bounded
    signed radial offset (origin_res >= 8, delta_max <= 90.0 s, symmetric [-d_max, +d_max] SQL/scalar parity),
    per-tier ZSTD border Parquet streaming sorted by origin_h3 ASC with pushdown, and zero residual temp tables.
    """

    def test_REG_WIDE_01_radial_offset_bounds_and_streaming(self) -> None:
        # 1. Production INI defaults & compute_effective_radial_delta_max numerical bounds + Fail-Fast
        prod_cfg = load_config(apply_override=False)
        min_res = int(prod_cfg["build_wide_feature_table_res12.radial_offset_min_origin_res"])
        max_sec = float(prod_cfg["build_wide_feature_table_res12.radial_offset_max_delta_sec"])
        assert min_res == 8 and max_sec == 90.0
        v_walk, v_bike, v_auto, ow = 1.33, 4.50 / 1.25, 9.70 / 1.30, 1.35
        assert compute_effective_radial_delta_max(7, 1220.6, v_auto, "auto", ow, min_res, max_sec) == 0.0
        assert compute_effective_radial_delta_max(9, 174.4, v_walk, "pedestrian", ow, min_res, max_sec) == 90.0
        assert compute_effective_radial_delta_max(9, 174.4, v_walk, "transit", ow, min_res, max_sec) == 90.0
        assert compute_effective_radial_delta_max(8, 461.4, v_bike, "bicycle", ow, min_res, max_sec) == 90.0
        assert abs(compute_effective_radial_delta_max(10, 65.9, v_walk, "pedestrian", ow, min_res, max_sec) - (65.9 / v_walk)) < 1e-9
        assert abs(compute_effective_radial_delta_max(10, 65.9, v_bike, "bicycle", ow, min_res, max_sec) - (65.9 / v_bike)) < 1e-9
        assert abs(compute_effective_radial_delta_max(9, 174.4, v_bike, "bicycle", ow, min_res, max_sec) - (174.4 / v_bike)) < 1e-9
        assert abs(compute_effective_radial_delta_max(9, 174.4, v_auto, "auto", ow, min_res, max_sec) - ((174.4 / v_auto) * ow)) < 1e-9
        assert abs(compute_effective_radial_delta_max(8, 461.4, v_auto, "auto", ow, min_res, max_sec) - ((461.4 / v_auto) * ow)) < 1e-9
        for bad_args in (
            (9, 174.4, 0.0, "pedestrian", ow, 8, 90.0), (9, 174.4, -1.0, "pedestrian", ow, 8, 90.0),
            (9, 174.4, v_walk, "pedestrian", ow, 8, -5.0), (9, -1.0, v_walk, "pedestrian", ow, 8, 90.0),
            (9, 174.4, v_walk, "pedestrian", 0.9, 8, 90.0),
        ):
            with pytest.raises(ValueError, match=r"\[REG-WIDE-01\]"):
                compute_effective_radial_delta_max(*bad_args)

        # 2. Exact SQL vs scalar symmetric [-d_max, +d_max] clamp parity & 3-way partition
        fn = WideFeatureTableRes12Processor._compute_continuous_bracket_time_scalar
        t_zero_r9 = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 0.0, 0.0, "pedestrian", 9, v_walk, ow, min_res, max_sec)
        t_in_cap = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 170.0, 0.0, "pedestrian", 9, v_walk, ow, min_res, 90.0)
        t_out_cap = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, -170.0, 0.0, "pedestrian", 9, v_walk, ow, min_res, 90.0)
        t_in_raw = fn(10, 15, 750.0, 500.0, 1000.0, 750.0, 0.0, 170.0, 0.0, "pedestrian", 9, v_walk, ow, min_res, None)
        assert abs((t_zero_r9 - t_in_cap) - 90.0) < 1e-9 and abs((t_out_cap - t_zero_r9) - 90.0) < 1e-9
        assert abs((t_zero_r9 - t_in_raw) - (170.0 / v_walk)) < 1e-9
        t_r7_e = fn(20, 30, 5000.0, 3000.0, 6000.0, 5000.0, 0.0, 800.0, 0.0, "auto", 7, v_auto, ow, min_res, max_sec, is_oneway=True)
        t_r7_w = fn(20, 30, 5000.0, 3000.0, 6000.0, 5000.0, 0.0, -800.0, 0.0, "auto", 7, v_auto, ow, min_res, max_sec, is_oneway=False)
        assert abs(t_r7_e - t_r7_w) < 1e-9

        # 3. Border Parquet ZSTD sorting (origin_h3 ASC), pushdown [o_lo, o_hi], O(1) skip & SQL clamp parity
        b_dir = self.tmp_path / "unit_borders"
        b_dir.mkdir(parents=True, exist_ok=True)
        o_lo_id, o_hi_id, o_far_id = 1000, 2000, 9999
        self.given_table("tmp_wide12_cell_coords", {"h3_cell": "BIGINT", "cx": "DOUBLE", "cy": "DOUBLE"}, [{"h3_cell": o_lo_id, "cx": 0.0, "cy": 0.0}, {"h3_cell": o_hi_id, "cx": 0.0, "cy": 0.0}])
        self.given_table(
            "tmp_wide12_spine", {"r12_idx": "INTEGER", "h3_res9": "BIGINT", "is_oneway": "BOOLEAN", "x_3035": "DOUBLE", "y_3035": "DOUBLE"},
            [
                {"r12_idx": 0, "h3_res9": o_lo_id, "is_oneway": False, "x_3035": 170.0, "y_3035": 0.0},
                {"r12_idx": 1, "h3_res9": o_lo_id, "is_oneway": False, "x_3035": -170.0, "y_3035": 0.0},
                {"r12_idx": 2, "h3_res9": o_hi_id, "is_oneway": False, "x_3035": 170.0, "y_3035": 0.0},
            ],
        )
        self.given_table(
            "tmp_wide12_tgt_single_agg", {"target_res": "SMALLINT", "target_h3": "BIGINT", "slug_idx": "SMALLINT", "cnt_weight": "INTEGER"},
            [{"target_res": 9, "target_h3": t_id, "slug_idx": 0, "cnt_weight": 1} for t_id in (10, 11, 12, 13)],
        )
        self.given_table(
            "tmp_wide12_tgt_multi_ent",
            {"target_res": "SMALLINT", "target_h3": "BIGINT", "slug_idx": "SMALLINT", "entity_idx": "INTEGER", "entity_weight": "INTEGER"},
            [{"target_res": 9, "target_h3": t_id, "slug_idx": 1, "entity_idx": 7, "entity_weight": 1} for t_id in (20, 21)],
        )
        # Insert o_hi_id BEFORE o_lo_id to prove ORDER BY origin_h3 ASC; t_hat_s=810 (core), 985 (band), 995 (>C+90 out), 820 (band)
        self.given_table(
            "tmp_wide12_tier_edges",
            {"origin_h3": "BIGINT", "target_h3": "BIGINT", "t_hat_s": "DOUBLE", "ux": "DOUBLE", "uy": "DOUBLE"},
            [
                {"origin_h3": o_id, "target_h3": t_id, "t_hat_s": th, "ux": 1.0, "uy": 0.0}
                for o_id, t_id, th in (
                    (o_hi_id, 11, 985.0), (o_lo_id, 10, 810.0), (o_lo_id, 11, 985.0), (o_lo_id, 12, 995.0),
                    (o_lo_id, 13, 820.0), (o_hi_id, 20, 985.0), (o_lo_id, 20, 985.0), (o_lo_id, 21, 988.0),
                )
            ],
        )
        r7_meta = export_tier_border_parquets(self.db, b_dir, 99, 8, [30], 0.0, 50_000)
        assert not r7_meta["has_border_single"] and not r7_meta["has_border_multi"] and list(b_dir.glob("*t99*")) == []
        bm = export_tier_border_parquets(self.db, b_dir, 0, 9, [15], 90.0, 50_000)
        assert bm["has_border_single"] and bm["has_border_multi"] and bm["single_min_o"] == o_lo_id and bm["single_max_o"] == o_hi_id
        for p_key in ("single_path", "multi_path"):
            p_f = bm[p_key]
            m_pq = pq.read_metadata(p_f.as_posix())
            assert m_pq.num_rows > 0 and m_pq.row_group(0).column(0).compression.upper() == "ZSTD"
            o_col = pq.read_table(p_f.as_posix(), columns=["origin_h3"]).column("origin_h3").to_pylist()
            assert o_col == sorted(o_col)
        tier_meta = {**bm, "c_mins": [15], "v_eff_mps": v_walk, "ow_delta": 0.0, "r_res_m": 174.4, "delta_max_s": 90.0}
        o_vec = np.array([o_lo_id, o_lo_id, o_hi_id], dtype=np.int64)
        d_vec = query_tier_border_window_deltas(self.db, 0, 2, 2, 9, 9, tier_meta, 2, orig_vec=o_vec)
        d_sql = query_tier_border_window_deltas(self.db, 0, 2, 2, 9, 9, tier_meta, 2, orig_vec=None)
        assert np.array_equal(d_vec[15], d_sql[15]) and d_vec[15].tolist() == [[2, 1], [0, 0], [1, 1]]
        self.given_table("tmp_wide12_tgt_single_r9", {"target_h3": "BIGINT", "slug_idx": "SMALLINT", "cnt_weight": "INTEGER"}, [{"target_h3": t_id, "slug_idx": 0, "cnt_weight": 1} for t_id in (10, 11, 12, 13)])
        self.given_table("tmp_wide12_win_sc", {"r12_idx": "INTEGER", "origin_h3": "BIGINT", "is_oneway": "BOOLEAN", "dx_e": "DOUBLE", "dy_e": "DOUBLE", "dn_e": "DOUBLE"}, [{"r12_idx": 0, "origin_h3": o_lo_id, "is_oneway": False, "dx_e": 170.0, "dy_e": 0.0, "dn_e": 170.0}, {"r12_idx": 1, "origin_h3": o_lo_id, "is_oneway": False, "dx_e": -170.0, "dy_e": 0.0, "dn_e": 170.0}, {"r12_idx": 2, "origin_h3": o_hi_id, "is_oneway": False, "dx_e": 170.0, "dy_e": 0.0, "dn_e": 170.0}])
        for ws in (2, 3):
            assert np.array_equal(query_tier_border_window_deltas(self.db, 0, 2, ws, 9, 9, tier_meta, 2, orig_vec=o_vec, precomputed_win_table="tmp_wide12_win_sc", tgt_single_table="tmp_wide12_tgt_single_r9")[15], d_vec[15])
        d_skip = query_tier_border_window_deltas(self.db, 0, 2, 2, 9, 9, tier_meta, 2, orig_vec=np.array([o_far_id] * 3, dtype=np.int64))
        assert d_skip[15].tolist() == [[0, 0], [0, 0], [0, 0]]
        for t_tmp in ("tmp_wide12_cell_coords", "tmp_wide12_spine", "tmp_wide12_tgt_single_agg", "tmp_wide12_tgt_single_r9", "tmp_wide12_win_sc", "tmp_wide12_tgt_multi_ent", "tmp_wide12_tier_edges"):
            self.db.execute(f"DROP TABLE IF EXISTS {t_tmp}")

        # 4. End-to-End Stage 52 WideFeatureTableRes12Processor: ZSTD borders for Res>=8, 0 for auto_r7, 0 residual tmp tables, cleanup
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.valhalla_cache_dir"] = (self.tmp_path / "a6_v3_cache").as_posix()
        self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"] = True
        self.config["build_wide_feature_table_res12.export_ascii_reports"] = True
        morph_dir, rout_dir = self.init_overture_v3_dirs("ov_a6_v3")
        _, dirs = self.create_wide_stage_dirs("ISO_WIDE_A6_E2E", ("build_daas_index_res12",))
        daas_dir = dirs["build_daas_index_res12"]
        _, _, c9_orig, c8_orig, _ = self.resolve_h3_hierarchy(50.812, 4.355)
        c7_orig, c6_orig = int(h3_int.cell_to_parent(c9_orig, 7)), int(h3_int.cell_to_parent(c9_orig, 6))
        c12_kids = sorted(h3_int.cell_to_children(c9_orig, 12), key=lambda c: h3_int.cell_to_latlng(c)[1])
        c12_w, c12_e = int(c12_kids[0]), int(c12_kids[-1])
        c9_r1_e = int(max(h3_int.grid_ring(c9_orig, 1), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c9_r3_e = int(max(h3_int.grid_ring(c9_orig, 3), key=lambda c: h3_int.cell_to_latlng(c)[1]))
        c12_r3_e = int(h3_int.cell_to_center_child(c9_r3_e, 12))
        c8_r3_e = int(h3_int.cell_to_parent(c9_r3_e, 8))
        idx_rows: List[Dict[str, str]] = []
        omap_rows: List[Dict[str, str]] = []
        for c12_x, seg in ((c12_e, "seg_e"), (c12_w, "seg_w")):
            lat_c, lon_c = h3_int.cell_to_latlng(c12_x)
            c11_x, c10_x = int(h3_int.cell_to_parent(c12_x, 11)), int(h3_int.cell_to_parent(c12_x, 10))
            idx_rows.append({
                "magnet_id": f"'{hex(c12_x)[2:]}'", "h3_res12": f"{c12_x}::BIGINT", "h3_res11": f"{c11_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "anchor_res11_h3_res12": f"{c12_x}::BIGINT", "anchor_res9_h3_res12": f"{c12_x}::BIGINT",
                "div_hash_id": "42::BIGINT", "segment_id": f"'{seg}'", "road_class": "'secondary'", "road_subclass": "'street'",
                "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT",
                "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT",
                "geometry": f"ST_Multi(ST_Transform(ST_Point({lon_c}, {lat_c}), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')",
            })
            omap_rows.append({
                "h3_res12": f"{c12_x}::BIGINT", "origin_res11": f"{c11_x}::BIGINT", "anchor_res12": f"{c12_x}::BIGINT",
                "h3_res10": f"{c10_x}::BIGINT", "h3_res9": f"{c9_orig}::BIGINT", "h3_res8": f"{c8_orig}::BIGINT",
                "h3_res7": f"{c7_orig}::BIGINT", "h3_res6": f"{c6_orig}::BIGINT", "segment_id": f"'{seg}'", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0",
            })
        self.write_contract_parquet("a6_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), idx_rows, daas_dir / "super_magnet_index.parquet")
        self.write_contract_parquet("a6_omap", ParquetContractValidator().get_contract("ov_origin_res12_to_res11_map"), omap_rows, rout_dir / "ov_origin_res12_to_res11_map.parquet")
        c11_r3 = int(h3_int.cell_to_parent(c12_r3_e, 11))
        self.write_contract_parquet(
            "a6_feat", ParquetContractValidator().get_contract("ov_super_magnet_features"),
            [{"entity_id": "'pharm_a6'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{hex(c12_r3_e)[2:]}'", "magnet_ids": f"['{hex(c12_r3_e)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_r3_e}::BIGINT", "h3_res11": f"{c11_r3}::BIGINT", "h3_res9": f"{c9_r3_e}::BIGINT"}],
            morph_dir / "ov_super_magnet_features.parquet",
        )
        v3p = resolve_valhalla_v3_cache_paths(self.config)
        sp = v3p["shared_isochrones_dir"] / format_h3_res6_v3_partition_filename(f"{c6_orig:x}", "isochrones_shared", str(v3p["osm_graph_hash"]))
        tp = v3p["transit_isochrones_dir"] / format_h3_res6_v3_partition_filename(f"{c6_orig:x}", "isochrones_transit", str(v3p["gtfs_bundle_hash"]))
        sp.parent.mkdir(parents=True, exist_ok=True); tp.parent.mkdir(parents=True, exist_ok=True)
        pyr_ctr = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        u_r10 = sorted({int(h3_int.cell_to_parent(c, 10)) for c in (c12_e, c12_w)})
        pyr_specs = [
            *((o10, 10, o10, 10, m, 2) for o10 in u_r10 for m in ("pedestrian", "bicycle")),
            (c9_orig, 9, c9_orig, 9, "pedestrian", 10), (c9_orig, 9, c9_r1_e, 9, "pedestrian", 10), (c9_orig, 9, c9_r3_e, 9, "pedestrian", 15),
            (c9_orig, 9, c9_orig, 9, "bicycle", 8), (c8_orig, 8, c9_orig, 9, "bicycle", 25), (c9_orig, 9, c9_orig, 9, "auto", 2),
            (c8_orig, 8, c9_orig, 9, "auto", 10), (c7_orig, 7, c8_orig, 8, "auto", 20), (c7_orig, 7, c8_r3_e, 8, "auto", 30),
        ]
        pyr_rows = [{"origin_h3": f"{o}::BIGINT", "origin_res": f"{or_}::SMALLINT", "target_h3": f"{t}::BIGINT", "target_res": f"{tr}::SMALLINT", "mode": f"'{m}'", "min_contour_min": f"{c}::SMALLINT"} for o, or_, t, tr, m, c in pyr_specs]
        tr_rows = [{"origin_h3": f"{c9_orig}::BIGINT", "origin_res": "9::SMALLINT", "target_h3": f"{t}::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": f"{c}::SMALLINT"} for t, c in ((c9_orig, 10), (c9_r3_e, 15))]
        self.write_contract_parquet("a6_pyr", pyr_ctr, pyr_rows, sp)
        self.write_contract_parquet("a6_tr", pyr_ctr, tr_rows, tp)
        rep_dir = self.tmp_path / "a6_reports"
        proc = WideFeatureTableRes12Processor(self.db, self.config)
        try:
            proc.process_wide_tables_res12(
                magnet_index_expr=f"read_parquet('{(daas_dir / 'super_magnet_index.parquet').as_posix()}')",
                magnet_features_expr=f"read_parquet('{(morph_dir / 'ov_super_magnet_features.parquet').as_posix()}')",
                tt_edges_expr=None, out_bool_table="out_a6_bool", out_count_table="out_a6_cnt",
                origin_map_expr=f"read_parquet('{(rout_dir / 'ov_origin_res12_to_res11_map.parquet').as_posix()}')",
                reports_out_dir=rep_dir,
            )
            borders_dir_ref = proc.borders_dir
            assert borders_dir_ref is not None and borders_dir_ref.exists()
            b_files = sorted(borders_dir_ref.glob("*.parquet"))
            assert len(b_files) >= 1 and not any(f.name.endswith("_t8.parquet") for f in b_files)
            assert all(pq.read_metadata(f.as_posix()).row_group(0).column(0).compression.upper() == "ZSTD" for f in b_files)
            live_tbls = {str(r[0]) for r in self.db.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
            assert not any(t.startswith(("tmp_wide12_border_", "tmp_wide12_tgt_single_r")) or t in ("tmp_wide12_tier_edges", "tmp_wide12_win_sc") for t in live_tbls)
            assert "monotonicity_violations=0" in (rep_dir / "reports" / "01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")
            cnt_rows = self.db.execute("SELECT h3_res12, poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian_count FROM out_a6_cnt ORDER BY h3_res12").fetchall()
            bool_rows = self.db.execute("SELECT h3_res12, is_poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian FROM out_a6_bool ORDER BY h3_res12").fetchall()
            assert all(v is not None and v >= 0 for _, v in cnt_rows) and [(h, v > 0) for h, v in cnt_rows] == bool_rows
            by_h = dict(cnt_rows)
            assert by_h[c12_e] == 1 and by_h[c12_w] == 0
        finally:
            proc.cleanup()
        assert not borders_dir_ref.exists()
