# tests/reg/wide_tables/test_REG_WIDE_02_unsnapped_zero_guard.py

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_wide_feature_table_res12 import (
    run as run_build_wide_feature_table_res12,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide02UnsnappedZeroGuard(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-02] Validates:
    1) Unsnapped isolated entities (h3_res12 = 0, h3_res9 > 0) in super_magnet_features are excluded
       from 01_selected_tuples_and_spine.sql, emitting 0 dead-zero columns (DEAD_ZERO_COL=0 | OK).
    2) poi_parking__parking does not pollute macro_cat_park_local_count.
    3) [CRITIQUE-01] Diffuse STRATUM_1..3 entities attach to elected NMS poles + entity_count_in_ring3 weight.
    4) [MAJEUR-01] & [MAJEUR-02] Sovereign hygiene filter tightness (31 -> 52) & zero phantom local presence.
    """

    def test_REG_WIDE_02_unsnapped_entities_excluded_and_zero_dead_cols(self) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        c12, c11, c9, c8, mag_hex = self.resolve_h3_hierarchy(50.812, 4.355)
        c12_b, c11_b, _, _, mag_b_hex = self.resolve_h3_hierarchy(50.814, 4.358)
        assert c11_b != c11

        run_dir, dirs = self.create_wide_stage_dirs(
            "ISO_WIDE02_TEST",
            ("snap_facade_entities_res12", "build_daas_index_res12", "backprop_tt_edges_res12", "prep_origins_res11", "build_pyramid_poles_nms", "prep_targets_0d_point"),
        )
        snap_dir, daas_dir, bp_dir = dirs["snap_facade_entities_res12"], dirs["build_daas_index_res12"], dirs["backprop_tt_edges_res12"]
        orig_dir, pyr_dir, t0d_dir = dirs["prep_origins_res11"], dirs["build_pyramid_poles_nms"], dirs["prep_targets_0d_point"]

        pt_geom = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        self.write_contract_parquet(
            "mock_w02_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {
                    "magnet_id": f"'{mag_hex}'", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT",
                    "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12}::BIGINT", "anchor_res9_h3_res12": f"{c12}::BIGINT",
                    "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'",
                    "road_class": "'residential'", "road_subclass": "'street'",
                    "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT",
                    "n_house_numbers": "1::SMALLINT", "n_bosa_units": "2::SMALLINT",
                    "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT", "geometry": pt_geom,
                },
                {
                    "magnet_id": f"'{mag_b_hex}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT",
                    "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12}::BIGINT",
                    "div_hash_id": "42::BIGINT", "segment_id": "'seg_2'",
                    "road_class": "'residential'", "road_subclass": "'street'",
                    "has_tram": "FALSE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT",
                    "n_house_numbers": "1::SMALLINT", "n_bosa_units": "1::SMALLINT",
                    "n_addresses": "1::SMALLINT", "n_pois": "1::SMALLINT", "geometry": pt_geom,
                },
            ],
            daas_dir / "super_magnet_index.parquet",
        )
        self.write_contract_parquet(
            "mock_w02_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'parking_1'", "entity_role": "'POI'", "primary_cat": "'parking'", "secondary_cat": "'parking'", "tuple_slug": "'poi_parking__parking'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'real_hosp'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'fake_hosp'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'cafe_b'", "entity_role": "'POI'", "primary_cat": "'cafe'", "secondary_cat": "'cafe'", "tuple_slug": "'poi_cafe__cafe'", "magnet_id": f"'{mag_b_hex}'", "magnet_ids": f"['{mag_b_hex}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'bakery_b'", "entity_role": "'POI'", "primary_cat": "'casual_eatery'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_casual_eatery__bakery'", "magnet_id": f"'{mag_b_hex}'", "magnet_ids": f"['{mag_b_hex}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'unsnapped_kiosk'", "entity_role": "'BUILDING'", "primary_cat": "'commercial'", "secondary_cat": "'kiosk'", "tuple_slug": "'bld_commercial__kiosk'", "magnet_id": "NULL", "magnet_ids": "[]::VARCHAR[]", "h3_res12": "0::BIGINT", "h3_res11": "0::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'unsnapped_brunch'", "entity_role": "'POI'", "primary_cat": "'restaurant'", "secondary_cat": "'breakfast_and_brunch_restaurant'", "tuple_slug": "'poi_restaurant__breakfast_and_brunch_restaurant'", "magnet_id": "NULL", "magnet_ids": "[]::VARCHAR[]", "h3_res12": "0::BIGINT", "h3_res11": "0::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
            snap_dir / "super_magnet_features.parquet",
        )
        self.write_contract_parquet(
            "mock_w02_orig",
            ParquetContractValidator.get_origins_res11_contract(),
            [{"origin_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res12": f"{c12}::BIGINT", "lon": "4.355", "lat": "50.812"}],
            orig_dir / "origins_res11.parquet",
        )
        self.write_contract_parquet(
            "mock_w02_poles",
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            [{
                "pole_id": "'nms_n1_retail_daily__p1'", "pole_stratum_slug": "'nms_n1_retail_daily'",
                "routing_stratum": "'STRATUM_1_PROXIMITY_R11'", "level_id": "'N1_PROXIMITY'",
                "elected_cell_h3": f"{c11}::BIGINT", "elected_h3_res": "11::SMALLINT",
                "entity_count_in_ring3": "7", "target_res11": f"{c11}::BIGINT",
                "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "lon": "4.355", "lat": "50.812",
            }],
            pyr_dir / "elected_nms_poles_res11.parquet",
        )
        self.write_contract_parquet(
            "mock_w02_t0d",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [
                {"entity_id": "'real_hosp'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "target_res11": f"{c11}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'park_1'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "target_res11": f"{c11}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'nms_n1_retail_daily__p1'", "entity_role": "'NMS_POLE'", "tuple_slug": "'nms_n1_retail_daily'", "target_res11": f"{c11}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "lon": "4.355", "lat": "50.812"},
            ],
            t0d_dir / "targets_0d_point_res11.parquet",
        )
        self.write_contract_parquet(
            "mock_w02_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'bicycle'", "travel_time_sec": "30::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'transit'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'auto'", "travel_time_sec": "20::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12_b}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "90::SMALLINT", "network_dist_m": "120"},
            ],
            bp_dir / "res12_tt_edges.parquet",
        )

        run_build_wide_feature_table_res12(
            self.config, run_dir, "build_wide_feature_table_res12",
            {
                "snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir,
                "backprop_tt_edges_res12": bp_dir, "prep_origins_res11": orig_dir,
                "build_pyramid_poles_nms": pyr_dir, "prep_targets_0d_point": t0d_dir,
            },
        )
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_cnt = w12_dir / "wide_feature_count_res12.parquet"
        rep_txt = (w12_dir / "reports" / "01_report_wide_res12_monotonicity_and_coverage.txt").read_text(encoding="utf-8")

        assert "DEAD_ZERO_COL=0 (none)" in rep_txt
        cnt_cols = {
            str(r[0])
            for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_cnt.as_posix()}')").fetchall()
        }
        assert "bld_commercial__kiosk_local_count" not in cnt_cols
        assert "poi_restaurant__breakfast_and_brunch_restaurant_local_count" not in cnt_cols

        row_c12 = self.db.execute(
            f"SELECT lu_park__park_local_count, macro_cat_park_local_count, "
            f"macro_cat_restaurant_all_5m_pedestrian_count, nms_n1_retail_daily_5m_pedestrian_count, "
            f"poi_hospital__hospital_local_count, poi_hospital__hospital_5m_pedestrian_count, "
            f"poi_cafe__cafe_local_count "
            f"FROM read_parquet('{pq_cnt.as_posix()}') WHERE h3_res12 = {c12}"
        ).fetchone()
        assert row_c12 == (1, 1, 1, 7, 1, 1, 0)
        assert "SATURATED_RADIUS_COL(>=99%)" in rep_txt

        # Verify per-group monotonicity counts in Table 1 and adjacent contour pair (5m -> 10m) saturation detection
        proc_w = WideFeatureTableRes12Processor(self.db, config=self.config)
        proc_w.get_wide_isochrone_tuples_cfg()
        self.given_table(
            "mock_w02_mono",
            {
                "h3_res12": "BIGINT",
                "poi_hospital__hospital_5m_pedestrian_count": "INTEGER",
                "poi_hospital__hospital_10m_pedestrian_count": "INTEGER",
                "lu_park__park_5m_pedestrian_count": "INTEGER",
                "lu_park__park_10m_pedestrian_count": "INTEGER",
            },
            [
                {"h3_res12": f"{c12}::BIGINT", "poi_hospital__hospital_5m_pedestrian_count": "2", "poi_hospital__hospital_10m_pedestrian_count": "1", "lu_park__park_5m_pedestrian_count": "3", "lu_park__park_10m_pedestrian_count": "3"},
                {"h3_res12": f"{c12_b}::BIGINT", "poi_hospital__hospital_5m_pedestrian_count": "1", "poi_hospital__hospital_10m_pedestrian_count": "2", "lu_park__park_5m_pedestrian_count": "2", "lu_park__park_10m_pedestrian_count": "2"},
            ],
        )
        _, rep_m = proc_w.generate_wide_res12_audit_report(
            self.tmp_path / "w02_mono_rep",
            "mock_w02_mono",
            [],
            [
                ("poi_hospital__hospital", "INDIVIDUAL", 5, "pedestrian"),
                ("poi_hospital__hospital", "INDIVIDUAL", 10, "pedestrian"),
                ("lu_park__park", "INDIVIDUAL", 5, "pedestrian"),
                ("lu_park__park", "INDIVIDUAL", 10, "pedestrian"),
            ],
        )
        rep_m_txt = rep_m.read_text(encoding="utf-8")
        assert "monotonicity_violations=1" in rep_m_txt
        assert "SATURATED_RADIUS_COL(>=99%)=1 (lu_park__park_10m_pedestrian_count(100.0%))" in rep_m_txt
        t1_lines = [ln for ln in rep_m_txt.splitlines() if "macro_cat_healthcare" in ln or "macro_cat_park" in ln]
        assert any("macro_cat_healthcare" in ln and "| 1" in ln for ln in t1_lines)
        assert any("macro_cat_park" in ln and "| 0" in ln for ln in t1_lines)
