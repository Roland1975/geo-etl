# tests/reg/valhalla/test_REG_VAL_08_routing_stratum_and_be_calibration.py
# VERSION ID: 07

import csv
from pathlib import Path
from typing import Any, Dict, List
import h3.api.basic_int as h3_int
import pytest

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_pyramid_poles_nms import run as run_build_pyramid_poles_nms
from executors.exec_build_wide_feature_table_res12 import (
    run as run_build_wide_feature_table_res12,
)
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from tests.base_test import BaseValhallaTest


class TestRegVal08RoutingStratumAndBeCalibration(BaseValhallaTest):
    """
    [REG-VAL-08] Validates:
    1) Cross-CSV 5-stratum 1:1 bijection (51/33/264/21/420), quota_group_slug, and pyramid_strata_nms_cfg.csv (6 strata).
    2) Fail-Fast ValueError on invalid STRATUM_0_DISCRETE_POLE quota/enabled or cross-CSV emit_individual_iso_cols mismatch.
    3) End-to-end build_pyramid_poles_nms ('URBAN_ABS' + 'RURAL_REL_RES8'), zero orphan origin_res11 anchors, and 3-table ASCII report.
    """

    def test_REG_VAL_08_routing_stratum_bridge_be_quotas_and_fail_fast(self) -> None:
        rt_text = Path("config/csv/routing_tuples_cfg.csv").read_text(encoding="utf-8")
        wi_text = Path("config/csv/wide_isochrone_tuples_cfg.csv").read_text(encoding="utf-8")
        kpi_text = Path("config/csv/wide_daas_kpis_cfg.csv").read_text(encoding="utf-8")
        rm_text = Path("config/csv/road_magnets_cfg.csv").read_text(encoding="utf-8")
        ps_text = Path("config/csv/pyramid_strata_nms_cfg.csv").read_text(encoding="utf-8")
        for txt in (rt_text, wi_text, kpi_text, rm_text):
            assert "routing_stratum" in txt and "STRATUM_0_DISCRETE_POLE" in txt

        rt_rows = list(csv.DictReader([ln for ln in rt_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        wi_rows = list(csv.DictReader([ln for ln in wi_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        kpi_rows = list(csv.DictReader([ln for ln in kpi_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        rm_rows = list(csv.DictReader([ln for ln in rm_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        ps_rows = list(csv.DictReader([ln for ln in ps_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))

        assert len(rt_rows) == 795 and len(wi_rows) == 795 and len(ps_rows) == 6
        rt_map = {r["tuple_slug"]: r for r in rt_rows}
        wi_map = {r["tuple_slug"]: r for r in wi_rows}
        assert {k: (v["routing_stratum"], v["quota_group_slug"]) for k, v in rt_map.items()} == {
            k: (v["routing_stratum"], v["quota_group_slug"]) for k, v in wi_map.items()
        }

        s0_p = [r for r in rt_rows if r["routing_stratum"] == "STRATUM_0_DISCRETE_POLE"]
        s1_r11 = [r for r in rt_rows if r["routing_stratum"] == "STRATUM_1_PROXIMITY_R11"]
        s2_r10 = [r for r in rt_rows if r["routing_stratum"] == "STRATUM_2_QUARTER_R10"]
        s3_r9 = [r for r in rt_rows if r["routing_stratum"] == "STRATUM_3_CATCHMENT_R9"]
        s0_nr = [r for r in rt_rows if r["routing_stratum"] == "STRATUM_0_NON_ROUTED"]
        assert (len(s0_p), len(s1_r11), len(s2_r10), len(s3_r9), len(s0_nr)) == (51, 35, 267, 22, 420)
        assert len({r["quota_group_slug"] for r in s0_p}) == 21
        assert all(r["enabled"] == "true" and int(r["knn_quota"]) >= 1 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "true" for r in s0_p)
        assert all(
            (int(r["knn_quota"]) == 1 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "true")
            if r["entity_role"] == "NMS_POLE"
            else (int(r["knn_quota"]) == 0 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "false")
            for r in (*s1_r11, *s2_r10, *s3_r9, *s0_nr)
        )
        assert len(kpi_rows) == 75
        assert (
            sum(1 for r in kpi_rows if r["routing_stratum"] == "STRATUM_0_DISCRETE_POLE"),
            sum(1 for r in kpi_rows if r["routing_stratum"] == "STRATUM_1_PROXIMITY_R11"),
            sum(1 for r in kpi_rows if r["routing_stratum"] == "STRATUM_2_QUARTER_R10"),
            sum(1 for r in kpi_rows if r["routing_stratum"] == "STRATUM_3_CATCHMENT_R9"),
            sum(1 for r in kpi_rows if r["routing_stratum"] == "STRATUM_0_NON_ROUTED"),
        ) == (50, 4, 7, 5, 9)
        active_wi_0_3 = [r for r in wi_rows if r["routing_stratum"] != "STRATUM_0_NON_ROUTED"]
        assert len(active_wi_0_3) == 375 and all(r["macro_feature_group"] != "NONE" for r in active_wi_0_3)
        assert sum(1 for r in rm_rows if r["routing_stratum"] == "STRATUM_0_DISCRETE_POLE") == 6
        assert sum(1 for r in rm_rows if r["routing_stratum"] == "STRATUM_0_NON_ROUTED") == 6
        assert all("rural_max_origins_res8" in r and "input_quota_groups_pipe" in r for r in ps_rows)
        assert all("is_macro_regional_target" in r for r in rt_rows)
        br_text = Path("config/csv/brands_affluence_cfg.csv").read_text(encoding="utf-8")
        br_rows = list(csv.DictReader([ln for ln in br_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        assert sum(1 for r in br_rows if r["requires_brand_or_exact"] == "true") == 9

        bad_rt = self.tmp_path / "bad_routing_tuples_cfg.csv"
        bad_rt.write_text(
            rt_text.replace(
                "poi_pharmacy_and_drug_store__pharmacy,POI,pharmacy_and_drug_store,pharmacy,STRATUM_0_DISCRETE_POLE,pharmacy,0D_POINT,SNAP_MAGNET_RES11,false,11,NONE,NONE,0,11,900:1200,600:2500,1200:4500,600:4500,2,0,false,true",
                "poi_pharmacy_and_drug_store__pharmacy,POI,pharmacy_and_drug_store,pharmacy,STRATUM_0_DISCRETE_POLE,pharmacy,0D_POINT,SNAP_MAGNET_RES11,false,11,NONE,NONE,0,11,900:1200,600:2500,1200:4500,600:4500,0,0,false,true",
            ),
            encoding="utf-8",
        )
        cfg_bad_rt = dict(self.config)
        cfg_bad_rt["prep_targets_0d_point.routing_tuples_cfg_csv"] = bad_rt.as_posix()
        with pytest.raises(ValueError, match=r"\[REG-VAL-08\]"):
            PrepTargets0dPointProcessor(self.db, config=cfg_bad_rt).get_routing_tuples_0d_cfg()

        bad_wi = self.tmp_path / "bad_wide_isochrone_tuples_cfg.csv"
        bad_wi.write_text(
            wi_text.replace(
                "poi_cafe__cafe,POI,cafe,cafe,STRATUM_1_PROXIMITY_R11,nms_n1_retail_daily,true,1:M,true,false",
                "poi_cafe__cafe,POI,cafe,cafe,STRATUM_1_PROXIMITY_R11,nms_n1_retail_daily,true,1:M,true,true",
            ),
            encoding="utf-8",
        )
        cfg_bad_wi = dict(self.config)
        cfg_bad_wi["build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv"] = bad_wi.as_posix()
        with pytest.raises(ValueError, match=r"\[REG-VAL-08\]"):
            WideFeatureTableRes12Processor(self.db, config=cfg_bad_wi).get_wide_isochrone_tuples_cfg()

        self.config["global.export_parquet"] = True
        c12_u = int(h3_int.latlng_to_cell(50.812, 4.355, 12))
        c11_u, c10_u, c9_u, c8_u = (int(h3_int.cell_to_parent(c12_u, r)) for r in (11, 10, 9, 8))
        mag_u = hex(c12_u)[2:]
        c12_r = int(h3_int.latlng_to_cell(50.650, 4.100, 12))
        c11_r, c10_r, c9_r, c8_r = (int(h3_int.cell_to_parent(c12_r, r)) for r in (11, 10, 9, 8))
        mag_r = hex(c12_r)[2:]

        run_dir = self.tmp_path / "data" / "runs" / "ISO_VAL08_TEST"
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        orig_dir = get_stage_run_dir(self.config, run_dir, "prep_origins_res11")
        bp_dir = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")
        for d in (snap_dir, daas_dir, orig_dir, bp_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.given_table(
            "mock_v08_orig",
            ParquetContractValidator.get_origins_res11_contract(),
            [
                {"origin_res11": f"{c11_u}::BIGINT", "anchor_res12": f"{c12_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "2::SMALLINT", "x_3812": "649000.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"origin_res11": f"{c11_r}::BIGINT", "anchor_res12": f"{c12_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "630000.0", "y_3812": "645000.0", "lon": "4.100", "lat": "50.650"},
            ],
        )
        self.db.execute(f"COPY mock_v08_orig TO '{(orig_dir / 'origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v08_map",
            ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
            [
                {"h3_res12": f"{c12_u}::BIGINT", "origin_res11": f"{c11_u}::BIGINT", "anchor_res12": f"{c12_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
                {"h3_res12": f"{c12_r}::BIGINT", "origin_res11": f"{c11_r}::BIGINT", "anchor_res12": f"{c12_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
            ],
        )
        self.db.execute(f"COPY mock_v08_map TO '{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_v08_idx",
            ParquetContractValidator.get_super_magnet_index_contract(),
            [
                {"magnet_id": f"'{mag_u}'", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res10": f"{c10_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "anchor_res11_h3_res12": f"{c12_u}::BIGINT", "anchor_res9_h3_res12": f"{c12_u}::BIGINT", "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'", "road_class": "'residential'", "road_subclass": "'street'", "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "12::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))::GEOMETRY('EPSG:3812')"},
                {"magnet_id": f"'{mag_r}'", "h3_res12": f"{c12_r}::BIGINT", "h3_res11": f"{c11_r}::BIGINT", "h3_res10": f"{c10_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "anchor_res11_h3_res12": f"{c12_r}::BIGINT", "anchor_res9_h3_res12": f"{c12_r}::BIGINT", "div_hash_id": "43::BIGINT", "segment_id": "'seg_2'", "road_class": "'residential'", "road_subclass": "'street'", "has_tram": "FALSE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "1::SMALLINT", "n_addresses": "1::SMALLINT", "n_pois": "4::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(630000 645000)'))::GEOMETRY('EPSG:3812')"},
            ],
        )
        self.db.execute(f"COPY mock_v08_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        feat_rows: List[Dict[str, Any]] = [
            {"entity_id": "'poi_s0_pharm'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "name_fr": "'Pharmacie'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_s1_cafe'", "entity_role": "'POI'", "primary_cat": "'cafe'", "secondary_cat": "'cafe'", "tuple_slug": "'poi_cafe__cafe'", "name_fr": "'Delhaize Cafe'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_s2_bank'", "entity_role": "'POI'", "primary_cat": "'bank_or_credit_union'", "secondary_cat": "'bank'", "tuple_slug": "'poi_bank_or_credit_union__bank'", "name_fr": "'BNP'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
        ]
        for idx in range(8):
            feat_rows.append({"entity_id": f"'poi_u_ret_{idx}'", "entity_role": "'POI'", "primary_cat": "'casual_eatery'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_casual_eatery__bakery'", "name_fr": "'Delhaize Proxy'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"})
        for idx in range(4):
            feat_rows.append({"entity_id": f"'poi_r_ret_{idx}'", "entity_role": "'POI'", "primary_cat": "'casual_eatery'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_casual_eatery__bakery'", "name_fr": "'Boulangerie Village'", "magnet_id": f"'{mag_r}'", "magnet_ids": f"['{mag_r}']::VARCHAR[]", "h3_res12": f"{c12_r}::BIGINT", "h3_res11": f"{c11_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT"})
        self.given_table("mock_v08_feat", ParquetContractValidator.get_super_magnet_features_contract(), feat_rows)
        self.db.execute(f"COPY mock_v08_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_pyramid_poles_nms(
            self.config, run_dir, "build_pyramid_poles_nms",
            {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "prep_origins_res11": orig_dir},
        )
        pyr_dir = get_stage_run_dir(self.config, run_dir, "build_pyramid_poles_nms")
        pq_scores = pyr_dir / "magnet_pyramid_scores_res12.parquet"
        pq_poles = pyr_dir / "elected_nms_poles_res11.parquet"
        rep_pyr = pyr_dir / "reports" / "01_report_pyramid_ring3_and_nms_poles.txt"
        assert pq_scores.exists() and pq_poles.exists() and rep_pyr.exists()
        regimes = {
            str(r[0]): (str(r[1]), int(r[2]))
            for r in self.db.execute(
                f"SELECT selection_regime, pole_stratum_slug, target_res11 FROM read_parquet('{pq_poles.as_posix()}') "
                f"WHERE pole_stratum_slug = 'nms_n1_retail_daily'"
            ).fetchall()
        }
        assert "URBAN_ABS" in regimes and "RURAL_REL_RES8" in regimes
        assert regimes["URBAN_ABS"][1] == c11_u and regimes["RURAL_REL_RES8"][1] == c11_r
        rep_pyr_txt = rep_pyr.read_text(encoding="utf-8")
        assert "DISTRIBUTION_PYRAMID_RING3_SCORES" in rep_pyr_txt
        assert "BENCHMARK_NMS_K3_THRESHOLD_REGIMES" in rep_pyr_txt
        assert "AUDIT_ORIGIN_RES11_ANCHOR_ATTACHMENT" in rep_pyr_txt

        run_prep_targets_0d_point(
            self.config, run_dir, "prep_targets_0d_point",
            {"snap_facade_entities_res12": snap_dir, "prep_origins_res11": orig_dir, "build_pyramid_poles_nms": pyr_dir},
        )
        t0d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")
        t0d_slugs = {
            str(r[0]) for r in self.db.execute(
                f"SELECT DISTINCT tuple_slug FROM read_parquet('{(t0d_dir / 'targets_0d_point_res11.parquet').as_posix()}')"
            ).fetchall()
        }
        assert {"poi_pharmacy_and_drug_store__pharmacy", "nms_n1_retail_daily"}.issubset(t0d_slugs)
        assert "poi_cafe__cafe" not in t0d_slugs and "poi_bank_or_credit_union__bank" not in t0d_slugs
        rep_31_txt = (t0d_dir / "reports" / "01_report_targets_0d_colocation_and_hygiene.txt").read_text(encoding="utf-8")
        assert "CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS" in rep_31_txt

        self.given_table(
            "mock_v08_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12_u}::BIGINT", "target_res12": f"{c12_u}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12_u}::BIGINT", "target_res12": f"{c12_u}::BIGINT", "mode": "'bicycle'", "travel_time_sec": "30::SMALLINT", "network_dist_m": "80"},
                {"origin_res12": f"{c12_u}::BIGINT", "target_res12": f"{c12_u}::BIGINT", "mode": "'auto'", "travel_time_sec": "20::SMALLINT", "network_dist_m": "80"},
            ],
        )
        self.db.execute(f"COPY mock_v08_edges TO '{(bp_dir / 'res12_tt_edges.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_wide_feature_table_res12(
            self.config, run_dir, "build_wide_feature_table_res12",
            {
                "snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir,
                "prep_origins_res11": orig_dir, "build_pyramid_poles_nms": pyr_dir,
                "prep_targets_0d_point": t0d_dir, "backprop_tt_edges_res12": bp_dir,
            },
        )
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_cnt = w12_dir / "wide_feature_count_res12.parquet"
        cnt_cols = {str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_cnt.as_posix()}')").fetchall()}
        assert "poi_pharmacy_and_drug_store__pharmacy_local_count" in cnt_cols
        assert "poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian_count" in cnt_cols
        assert "nms_n1_retail_daily_5m_pedestrian_count" in cnt_cols
        assert "poi_cafe__cafe_local_count" in cnt_cols
        assert "poi_cafe__cafe_5m_pedestrian_count" not in cnt_cols
        assert "poi_bank_or_credit_union__bank_local_count" in cnt_cols
        assert "poi_bank_or_credit_union__bank_5m_pedestrian_count" not in cnt_cols
        nms_val = self.db.execute(
            f"SELECT MAX(nms_n1_retail_daily_5m_pedestrian_count) FROM read_parquet('{pq_cnt.as_posix()}')"
        ).fetchone()
        assert nms_val is not None and int(nms_val[0]) >= 10
