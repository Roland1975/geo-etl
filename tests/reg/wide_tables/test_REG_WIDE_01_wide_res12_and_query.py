# tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py

import h3.api.basic_int as h3_int
import pytest

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_wide_query import WideTableQueryEngine
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_h3_res6_partition_filename, get_stage_run_dir, resolve_valhalla_cache_paths
from executors.exec_build_wide_feature_table_res12 import run as run_build_wide_feature_table_res12
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01WideRes12AndQuery(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01], [GLOBAL-ARC-34], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates Stage 52
    (build_wide_feature_table_res12 driven by wide_isochrone_tuples_cfg.csv) and WideTableQueryEngine.
    """

    def test_REG_WIDE_01_dual_wide_res12_tables_and_query_engine(self) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        c12, c11, c9, c8, mag_hex = self.resolve_h3_hierarchy(50.812, 4.355)
        c12_b, _, _, _, mag_b_hex = self.resolve_h3_hierarchy(50.8125, 4.3558)
        run_dir, dirs = self.create_wide_stage_dirs(
            "ISO_WIDE_RES12_TEST", ("snap_facade_entities_res12", "build_daas_index_res12", "backprop_tt_edges_res12")
        )
        snap_dir, daas_dir, bp_dir = dirs["snap_facade_entities_res12"], dirs["build_daas_index_res12"], dirs["backprop_tt_edges_res12"]

        self.write_contract_parquet("mock_w12_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), [{
            "magnet_id": f"'{mag_hex}'", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT",
            "anchor_res11_h3_res12": f"{c12}::BIGINT", "anchor_res9_h3_res12": f"{c12}::BIGINT", "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'",
            "road_class": "'secondary'", "road_subclass": "'street'", "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "2::SMALLINT",
            "n_house_numbers": "4::SMALLINT", "n_bosa_units": "8::SMALLINT", "n_addresses": "10::SMALLINT", "n_pois": "1::SMALLINT",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')",
        }], daas_dir / "super_magnet_index.parquet")
        self.write_contract_parquet(
            "mock_w12_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'bld_1'", "entity_role": "'BUILDING'", "primary_cat": "'residential'", "secondary_cat": "'house'", "tuple_slug": "'bld_residential__house'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'poi_1'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_b_hex}'", "magnet_ids": f"['{mag_b_hex}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
            snap_dir / "super_magnet_features.parquet",
        )
        self.write_contract_parquet(
            "mock_w12_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "180::SMALLINT", "network_dist_m": "220"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'bicycle'", "travel_time_sec": "90::SMALLINT", "network_dist_m": "250"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'transit'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "400"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'auto'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "1500"},
            ],
            bp_dir / "res12_tt_edges.parquet",
        )

        run_build_wide_feature_table_res12(
            self.config, run_dir, "build_wide_feature_table_res12",
            {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_dir},
        )
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_bool = w12_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = w12_dir / "wide_feature_count_res12.parquet"
        audit_pq = w12_dir / "reports/audit_wide_features_coverage.parquet"
        rep_txt = w12_dir / "reports/01_report_wide_res12_monotonicity_and_coverage.txt"
        assert pq_bool.exists() and pq_cnt.exists() and audit_pq.exists() and rep_txt.exists()
        rep_content = rep_txt.read_text(encoding="utf-8")
        assert "CROSS_SUMMARY_WIDE_FEATURES_BY_STRATUM_AND_GROUP" in rep_content
        assert "PROBE_ISOCHRONE_MONOTONICITY" in rep_content and "PROBE_DEAD_OR_SATURATED_COLUMNS" in rep_content
        assert "DEAD_ZERO_COL=0 (none)" in rep_content and "BOOL_SAT_100PCT=0 (none)" in rep_content

        qe = WideTableQueryEngine(self.db, config=self.config)
        iso_res = qe.query_by_isochrone(
            f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')",
            c12, "pedestrian", 5, {"has_bld_residential__house": True, "is_poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian": True, "has_macro_cat_healthcare": True},
        )
        assert iso_res.num_rows == 1
        poly_res = qe.query_by_polygon(
            f"read_parquet('{pq_bool.as_posix()}')", [4.350, 50.810, 4.360, 50.815], ["has_route_tram", "has_bld_residential__house"]
        )
        assert poly_res.num_rows == 1
        assert qe.query_by_polygon(f"read_parquet('{pq_bool.as_posix()}')", [4.350, 50.810, 4.360, 50.815], target_res=10).num_rows == 1
        assert WideTableQueryEngine._parse_h3_int("891942653477000") == int("891942653477000", 16)
        assert WideTableQueryEngine._parse_h3_int("0x891942653477000") == int("891942653477000", 16)
        bool_expr, edge_expr = f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')"
        for bad_orig, bad_mode, bad_cnt, bad_flt in (
            (c12, "invalid_mode", 5, None), (c12, "pedestrian", 0, None), (c12, "pedestrian", True, None),
            (c12, "pedestrian", "bad", None), ("not_hex", "pedestrian", 5, None), (c12, "pedestrian", 5, {"non_existent_flag": True}),
        ):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\].*\[GLOBAL-ARC-34\]"):
                qe.query_by_isochrone(bool_expr, edge_expr, bad_orig, bad_mode, bad_cnt, bad_flt)  # type: ignore[arg-type]
        for bad_poly, bad_flt, bad_res in (
            ([4.360, 50.815, 4.350, 50.810], None, None), ([4.350, 50.810, 4.360, 50.815], None, 16),
            ([4.350, 50.810, 4.360, 50.815], None, True), (["a", "b", "c", "d"], None, None),
            ([float("nan"), 50.81, 4.36, 50.82], None, None), ([4.35, float("inf"), 4.36, 50.82], None, None),
            ([3924000.0, 3093000.0, 3925000.0, 3094000.0], None, None), ([4.350, 50.810, 4.360, 50.815], {"non_existent_flag": True}, None),
        ):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\].*\[GLOBAL-ARC-34\]"):
                qe.query_by_polygon(bool_expr, bad_poly, bad_flt, target_res=bad_res)  # type: ignore[arg-type]
        cnt_row = self.db.execute(
            f"SELECT poi_pharmacy_and_drug_store__pharmacy_5m_auto_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_10m_auto_count, "
            f"lu_park__park_5m_pedestrian_count, "
            f"macro_cat_healthcare_5m_pedestrian_count "
            f"FROM read_parquet('{pq_cnt.as_posix()}')"
        ).fetchone()
        assert cnt_row == (1, 1, 1, 1)

        c9_nbr = int(next(iter(h3_int.grid_ring(c9, 1))))
        c12_nbr = int(h3_int.cell_to_center_child(c9_nbr, 12))
        c11_nbr = int(h3_int.cell_to_parent(c12_nbr, 11))
        self.given_table(
            "mock_w12_feat_r9",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'bld_1'", "entity_role": "'BUILDING'", "primary_cat": "'residential'", "secondary_cat": "'house'", "tuple_slug": "'bld_residential__house'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'poi_1'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_r9'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_r9'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{hex(c12_nbr)[2:]}'", "magnet_ids": f"['{hex(c12_nbr)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_nbr}::BIGINT", "h3_res11": f"{c11_nbr}::BIGINT", "h3_res9": f"{c9_nbr}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_w12_feat_r9 TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        cfg_iso = dict(self.config)
        cfg_iso["global.valhalla_cache_dir"] = (self.tmp_path / "w12_iso_cache").as_posix()
        cfg_iso["build_wide_feature_table_res12.use_isochrones_res9_mask"] = True
        c6_hex = f"{h3_int.cell_to_parent(c9, 6):x}"
        ci_iso = resolve_valhalla_cache_paths(cfg_iso)
        iso_part = ci_iso["isochrones_res9_dir"] / format_h3_res6_partition_filename(c6_hex, "isochrones_res9", str(ci_iso["gtfs_bundle_hash"]))
        iso_part.parent.mkdir(parents=True, exist_ok=True)
        self.write_contract_parquet(
            "mock_w12_iso",
            ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
            [
                {"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_nbr}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "10::SMALLINT"},
                {"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9}::BIGINT", "mode": "'bicycle'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_nbr}::BIGINT", "mode": "'transit'", "min_contour_min": "15::SMALLINT"},
                {"origin_h3": f"{c8}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{c9}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"},
            ],
            iso_part,
        )
        run_dir_iso = self.tmp_path / "data" / "runs" / "ISO_WIDE_RES12_MASK"
        run_build_wide_feature_table_res12(
            cfg_iso, run_dir_iso, "build_wide_feature_table_res12",
            {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir},
        )
        pq_cnt_iso = get_stage_run_dir(cfg_iso, run_dir_iso, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet"
        iso_row = self.db.execute(
            f"SELECT lu_park__park_10m_pedestrian_count, lu_park__park_15m_transit_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_5m_auto_count, macro_cat_park_15m_transit_count "
            f"FROM read_parquet('{pq_cnt_iso.as_posix()}')"
        ).fetchone()
        assert iso_row == (1, 1, 1, 1)

        iso_part.unlink()
        run_dir_fb = self.tmp_path / "data" / "runs" / "ISO_WIDE_RES12_FB"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
            run_build_wide_feature_table_res12(cfg_iso, run_dir_fb, "build_wide_feature_table_res12", {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_dir})
        cfg_fb = dict(cfg_iso)
        cfg_fb["build_wide_feature_table_res12.use_isochrones_res9_mask"] = False
        run_build_wide_feature_table_res12(cfg_fb, run_dir_fb, "build_wide_feature_table_res12", {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_dir})
        pq_cnt_fb = get_stage_run_dir(cfg_fb, run_dir_fb, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet"
        assert int((self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{pq_cnt_fb.as_posix()}')").fetchone() or (0,))[0]) == 1

        # Analytical TOI spine tightness: halo magnet present in index/features but absent from origin_res12_to_res11_map
        c12_h, c11_h, c9_h, c8_h, mag_h_hex = self.resolve_h3_hierarchy(50.850, 4.420)
        run_dir_ht, ht_dirs = self.create_wide_stage_dirs("ISO_WIDE_HALO_TIGHT", ("snap_facade_entities_res12", "build_daas_index_res12", "prep_origins_res11", "backprop_tt_edges_res12"))
        self.write_contract_parquet("mock_ht_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"), [
            {"magnet_id": f"'{mag_hex}'", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12}::BIGINT", "anchor_res9_h3_res12": f"{c12}::BIGINT", "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'", "road_class": "'secondary'", "road_subclass": "'street'", "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"},
            {"magnet_id": f"'{mag_h_hex}'", "h3_res12": f"{c12_h}::BIGINT", "h3_res11": f"{c11_h}::BIGINT", "h3_res9": f"{c9_h}::BIGINT", "h3_res8": f"{c8_h}::BIGINT", "anchor_res11_h3_res12": f"{c12_h}::BIGINT", "anchor_res9_h3_res12": f"{c12_h}::BIGINT", "div_hash_id": "43::BIGINT", "segment_id": "'seg_h'", "road_class": "'tertiary'", "road_subclass": "'street'", "has_tram": "FALSE", "has_bus": "FALSE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "1::SMALLINT", "n_addresses": "1::SMALLINT", "n_pois": "1::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(3928000 3097000)'))::GEOMETRY('EPSG:3035')"},
        ], ht_dirs["build_daas_index_res12"] / "super_magnet_index.parquet")
        self.write_contract_parquet("mock_ht_feat", ParquetContractValidator.get_super_magnet_features_contract(), [
            {"entity_id": "'poi_toi'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            {"entity_id": "'poi_halo_only'", "entity_role": "'POI'", "primary_cat": "'cinema'", "secondary_cat": "'cinema'", "tuple_slug": "'poi_cinema__cinema'", "magnet_id": f"'{mag_h_hex}'", "magnet_ids": f"['{mag_h_hex}']::VARCHAR[]", "h3_res12": f"{c12_h}::BIGINT", "h3_res11": f"{c11_h}::BIGINT", "h3_res9": f"{c9_h}::BIGINT"},
        ], ht_dirs["snap_facade_entities_res12"] / "super_magnet_features.parquet")
        self.write_contract_parquet("mock_ht_omap", ParquetContractValidator.get_origin_res12_to_res11_map_contract(), [
            {"h3_res12": f"{c12}::BIGINT", "origin_res11": f"{c11}::BIGINT", "anchor_res12": f"{c12}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
        ], ht_dirs["prep_origins_res11"] / "origin_res12_to_res11_map.parquet")
        self.write_contract_parquet("mock_ht_edges", ParquetContractValidator.get_tt_edges_res12_contract(), [
            {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{tgt}::BIGINT", "mode": f"'{m}'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150"}
            for tgt in (c12, c12_h) for m in ("pedestrian", "bicycle", "transit", "auto")
        ], ht_dirs["backprop_tt_edges_res12"] / "res12_tt_edges.parquet")
        run_build_wide_feature_table_res12(self.config, run_dir_ht, "build_wide_feature_table_res12", ht_dirs)
        ht_out = get_stage_run_dir(self.config, run_dir_ht, "build_wide_feature_table_res12")
        assert self.db.execute(f"SELECT h3_res12 FROM read_parquet('{(ht_out / 'wide_feature_bool_res12.parquet').as_posix()}')").fetchall() == [(c12,)]
        assert self.db.execute(f"SELECT h3_res12 FROM read_parquet('{(ht_out / 'wide_feature_count_res12.parquet').as_posix()}')").fetchall() == [(c12,)]
        assert "DEAD_ZERO_COL=0 (none)" in (ht_out / "reports/01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")

        # Streaming multi-chunk Z-Order parity (chunk_rows=1 vs single-pass on 2-cell spine) [GLOBAL-ARC-44] [GLOBAL-ARC-50]
        ht_idx_e = f"read_parquet('{(ht_dirs['build_daas_index_res12'] / 'super_magnet_index.parquet').as_posix()}')"
        ht_feat_e = f"read_parquet('{(ht_dirs['snap_facade_entities_res12'] / 'super_magnet_features.parquet').as_posix()}')"
        ht_edge_e = f"read_parquet('{(ht_dirs['backprop_tt_edges_res12'] / 'res12_tt_edges.parquet').as_posix()}')"
        proc_s = WideFeatureTableRes12Processor(self.db, config=self.config)
        try:
            proc_s.process_wide_tables_res12(ht_idx_e, ht_feat_e, ht_edge_e, "v_s1_b", "v_s1_c", chunk_rows=1)
            assert proc_s.bool_chunks_dir is not None and sorted(p.name for p in proc_s.bool_chunks_dir.glob("*.parquet")) == ["chunk_00000.parquet", "chunk_00001.parquet"]
            assert proc_s.count_chunks_dir is not None and sorted(p.name for p in proc_s.count_chunks_dir.glob("*.parquet")) == ["chunk_00000.parquet", "chunk_00001.parquet"]
            rows_chunked_b = self.db.execute("SELECT * FROM v_s1_b").fetchall()
            rows_chunked_c = self.db.execute("SELECT * FROM v_s1_c").fetchall()
            assert [int(r[0]) for r in rows_chunked_b] == sorted([c12, c12_h])
            for v in ("orig", "omap", "t0d", "t1d", "t2d_s1", "t2d_sn", "epoles"):
                self.db.execute(f"DROP VIEW IF EXISTS tmp_empty_52_{v}")
            proc_s.process_wide_tables_res12(ht_idx_e, ht_feat_e, ht_edge_e, "v_s2_b", "v_s2_c", chunk_rows=100)
            assert rows_chunked_b == self.db.execute("SELECT * FROM v_s2_b").fetchall() and rows_chunked_c == self.db.execute("SELECT * FROM v_s2_c").fetchall()
        finally:
            proc_s.cleanup()
