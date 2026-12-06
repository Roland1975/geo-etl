# tests/reg/h3_contracts/test_REG_H3_SCH_03_magnet_and_wide_res12_contracts.py

import pytest

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import _xxh64_int64_udf
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch03MagnetAndWideRes12Contracts(H3ContractsSuiteMixin, BaseGeoETLTest):
    """
    [REG-H3-SCH-03], [REG-WIDE-01], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Validates Stage 18/30..35/52 H3 Res 12/11/10 SSOT contracts, xxh64_int64_udf, and dynamic tuple_slug validation.
    """

    def test_REG_H3_SCH_03_magnet_tt_and_dynamic_wide_res12_validation(self) -> None:
        from core.udfs.udfs_spatial import register_core_spatial_udfs
        register_core_spatial_udfs(self.db)
        h_val = self.db.execute("SELECT xxh64_int64_udf('BE|BRU|BXL|Uccle|Churchill')").fetchone()
        assert h_val is not None and isinstance(h_val[0], int) and h_val[0] == _xxh64_int64_udf("BE|BRU|BXL|Uccle|Churchill")

        c_div = ParquetContractValidator().get_contract("ov_division_lookup")
        pq_div = self.given_parquet("mock_div_lu", c_div, [{"div_hash_id": f"{h_val[0]}::BIGINT"}])
        assert ParquetContractValidator.validate_file(self.db, pq_div, c_div, require_misc=False)

        pt_3035 = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        c_topo = ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_road_topology_res12")
        pq_topo = self.given_parquet(
            "mock_road_topo", c_topo,
            [
                {"h3_res12": "100::BIGINT", "segment_id": "'seg_1'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "geometry": pt_3035},
                {"h3_res12": "100::BIGINT", "segment_id": "'seg_2'", "flow_direction": "'ONEWAY_FWD'", "is_true_intersection": "TRUE", "geometry": pt_3035},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_topo, c_topo, require_misc=False)

        c_rmag = ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_road_magnets_res12")
        pq_rmag = self.given_parquet(
            "mock_road_mag", c_rmag,
            [
                {"magnet_id": "'8c1fa44f41301ff'", "h3_res12": "100::BIGINT", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "geometry": pt_3035},
                {"magnet_id": "'8c1fa44f41303ff'", "h3_res12": "200::BIGINT", "flow_direction": "'PEDESTRIAN_ONLY'", "is_true_intersection": "FALSE", "geometry": pt_3035},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_rmag, c_rmag, require_misc=False)

        c_nuis = {**ParquetContractValidator().get_contract("ov_magnet_nuisances_res12"), "dist_rail_track_m": "DOUBLE", "dist_tram_track_m": "DOUBLE", "dist_bus_route_m": "DOUBLE"}
        assert len(c_nuis) == 14 and "dist_park_perim_m" in c_nuis and "dist_aerodrome_perim_m" in c_nuis
        pq_nuis = self.given_parquet(
            "mock_mag_nuis", c_nuis,
            [
                {"magnet_id": "'8c1fa44f41301ff'", "h3_res12": "100::BIGINT", "dist_park_perim_m": "0.0"},
                {"magnet_id": "'8c1fa44f41303ff'", "h3_res12": "200::BIGINT", "dist_park_perim_m": "120.5"},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_nuis, c_nuis, require_misc=False)

        c_idx = ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035")
        assert len(c_idx) == 63 and "dist_park_perim_m" in c_idx and "dist_campus_perim_m" in c_idx and "dist_aerodrome_perim_m" in c_idx
        pq_idx = self.given_parquet(
            "mock_mag_idx", c_idx,
            [
                {"magnet_id": "'8c1fa44f41301ff'", "h3_res12": "100::BIGINT", "geometry": pt_3035},
                {"magnet_id": "'8c1fa44f41303ff'", "h3_res12": "200::BIGINT", "geometry": pt_3035},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_idx, c_idx, require_misc=False)

        pq_idx_unsorted = self.given_parquet(
            "mock_mag_unsorted", c_idx,
            [
                {"magnet_id": "'8c1fa44f41303ff'", "h3_res12": "300::BIGINT", "geometry": pt_3035},
                {"magnet_id": "'8c1fa44f41301ff'", "h3_res12": "100::BIGINT", "geometry": pt_3035},
            ],
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\] Z-Order Sorting Violation"):
            ParquetContractValidator.validate_file(self.db, pq_idx_unsorted, c_idx, require_misc=False)

        c_feat = ParquetContractValidator().get_contract("ov_super_magnet_features")
        pq_feat = self.given_parquet("mock_mag_feat", c_feat, [{"entity_id": "'bld_1'", "h3_res12": "100::BIGINT"}])
        assert ParquetContractValidator.validate_file(self.db, pq_feat, c_feat, require_misc=False)

        c_mstats = {**ParquetContractValidator().get_contract("ov_magnet_bosa_stats_res12"), "has_surface_tram_line": "BOOLEAN", "has_surface_bus_line": "BOOLEAN", "n_transit_stops": "INTEGER"}
        pq_mstats = self.given_parquet(
            "mock_mag_stats", c_mstats,
            [{"magnet_id": "'8c1fa44f41301ff'", "h3_res12": "100::BIGINT", "n_bosa_units": "2::SMALLINT"}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_mstats, c_mstats, require_misc=False)

        c_bld3d = ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_building_3d_bosa_res12")
        pq_bld3d = self.given_parquet(
            "mock_bld_3d", c_bld3d,
            [{"entity_id": "'bld_1'", "h3_res12": "100::BIGINT", "is_residential_locked": "TRUE", "geometry": pt_3035}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_bld3d, c_bld3d, require_misc=False)

        c_hw = ParquetContractValidator().get_contract("ov_highway_access_targets")
        pq_hw = self.given_parquet("mock_hw_tgt", c_hw, [{"target_res12": "100::BIGINT", "target_slug": "'road_motorway'"}])
        assert ParquetContractValidator.validate_file(self.db, pq_hw, c_hw, require_misc=False)

        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        c_orig = v3.get_contract("ov_origins_res11")
        c_omap = v3.get_contract("ov_origin_res12_to_res11_map")
        c_pscores = ParquetContractValidator.get_magnet_pyramid_scores_res12_contract()
        c_epoles = ParquetContractValidator.get_elected_nms_poles_res11_contract()
        c_t0d = ParquetContractValidator.get_targets_0d_point_res11_contract()
        c_t1d = v3.get_contract("ov_targets_1d_line_res11")
        c_t2d_s1 = v3.get_contract("ov_targets_2d_single_street")
        c_t2d_sn = v3.get_contract("ov_targets_2d_multi_street")
        assert len(c_orig) == 16 and len(c_omap) == 11 and len(c_pscores) == 19 and len(c_epoles) == 25
        assert len(c_t0d) == 17 and len(c_t1d) == 17
        assert len(c_t2d_s1) == 28 and len(c_t2d_sn) == 28
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_orig_r11", c_orig, [{"origin_res11": "10::BIGINT"}]), c_orig, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_omap_r11", c_omap, [{"h3_res12": "100::BIGINT", "origin_res11": "10::BIGINT"}]), c_omap, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_pscores_r12", c_pscores, [{"h3_res12": "100::BIGINT"}, {"h3_res12": "200::BIGINT"}]), c_pscores, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_epoles_r11", c_epoles, [{"target_res11": "10::BIGINT"}, {"target_res11": "20::BIGINT"}]), c_epoles, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_t0d_r11", c_t0d, [{"target_res11": "10::BIGINT", "tuple_slug": "'stop_sncb__stop_rail'"}]), c_t0d, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_t1d_r11", c_t1d, [{"target_res11": "10::BIGINT", "tuple_slug": "'highway_motorway_onramp'"}]), c_t1d, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_t2d_s1", c_t2d_s1, [{"target_node_id": "10::BIGINT", "target_h3_res": "11::SMALLINT"}]), c_t2d_s1, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_t2d_sn", c_t2d_sn, [{"target_node_id": "10::BIGINT", "target_h3_res": "10::SMALLINT"}]), c_t2d_sn, require_misc=False)

        c_sparse = ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
        c_macro = ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
        c_probes = ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()
        assert len(c_sparse) == 5 and len(c_macro) == 5 and len(c_probes) == 6
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_sparse_r11", c_sparse, [{"origin_res11": "10::BIGINT", "target_res11": "10::BIGINT", "mode": "'pedestrian'"}]), c_sparse, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_macro_r9", c_macro, [{"parent_res9": "5::BIGINT", "target_res11": "20::BIGINT", "mode": "'auto'"}]), c_macro, require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, self.given_parquet("mock_probes_r9", c_probes, [{"parent_res9": "5::BIGINT", "hub_res11": "10::BIGINT", "tc_vs_car_ratio": "1.0"}]), c_probes, require_misc=False)

        c_tt = ParquetContractValidator.get_tt_matrix_res12_contract()
        assert (
            len(c_tt) == 75
            and "barrier_ratio_park_walk" in c_tt
            and "barrier_ratio_campus_walk" in c_tt
            and "disp_ratio_hospital_auto" in c_tt
            and "modal_tc_vs_auto_n3_urban_core" in c_tt
            and "barrier_ratio_n1_retail_walk" in c_tt
            and "gravity_scale_ratio_n1_n2" in c_tt
        )
        pq_tt = self.given_parquet("mock_tt_r12", c_tt, [{"h3_res12": "100::BIGINT", "h3_res9": "10::BIGINT"}])
        assert ParquetContractValidator.validate_file(self.db, pq_tt, c_tt, require_misc=False)

        c_bool = ParquetContractValidator.get_wide_feature_bool_res12_contract()
        dyn_bool_schema = {
            "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT",
            "div_hash_id": "BIGINT", "has_route_tram": "BOOLEAN", "has_route_bus": "BOOLEAN",
            "has_bld_residential__house": "BOOLEAN", "is_poi_pharmacy__pharmacy_5m_pedestrian": "BOOLEAN",
            "has_macro_cat_healthcare": "BOOLEAN", "is_macro_cat_healthcare_5m_pedestrian": "BOOLEAN",
        }
        pq_bool = self.given_parquet("mock_wide_bool", dyn_bool_schema, [{"h3_res12": "100::BIGINT"}])
        assert ParquetContractValidator.validate_file(self.db, pq_bool, c_bool, require_misc=False)

        c_cnt = ParquetContractValidator.get_wide_feature_count_res12_contract()
        dyn_cnt_schema = {
            "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT",
            "div_hash_id": "BIGINT", "total_local_buildings_count": "INTEGER",
            "total_local_house_numbers_count": "INTEGER", "total_local_bosa_units_count": "INTEGER",
            "total_local_addresses_count": "INTEGER", "total_local_pois_count": "INTEGER",
            "bld_residential__house_local_count": "INTEGER",
            "poi_pharmacy__pharmacy_5m_pedestrian_count": "INTEGER",
            "macro_cat_healthcare_local_count": "INTEGER",
            "macro_cat_healthcare_5m_pedestrian_count": "INTEGER",
        }
        pq_cnt = self.given_parquet("mock_wide_cnt", dyn_cnt_schema, [{"h3_res12": "100::BIGINT"}])
        assert ParquetContractValidator.validate_file(self.db, pq_cnt, c_cnt, require_misc=False)

        bad_dyn_schema = dict(dyn_bool_schema, invalid_col_name="BOOLEAN")
        pq_bad = self.given_parquet("mock_wide_bad", bad_dyn_schema, [{"h3_res12": "100::BIGINT"}])
        with pytest.raises(ValueError, match="Invalid dynamic column name 'invalid_col_name'"):
            ParquetContractValidator.validate_file(self.db, pq_bad, c_bool, require_misc=False)
