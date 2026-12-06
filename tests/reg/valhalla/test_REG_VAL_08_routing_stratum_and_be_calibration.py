# tests/reg/valhalla/test_REG_VAL_08_routing_stratum_and_be_calibration.py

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
from executors.exec_build_wide_feature_table_res12 import run as run_build_wide_feature_table_res12
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from tests.base_test import BaseValhallaTest


class TestRegVal08RoutingStratumAndBeCalibration(BaseValhallaTest):
    """[REG-VAL-08] Validates Cross-CSV 5-stratum bijection, Fail-Fast ValueErrors, and build_pyramid_poles_nms URBAN_ABS/RURAL_REL_RES8."""

    def test_REG_VAL_08_routing_stratum_bridge_be_quotas_and_fail_fast(self) -> None:
        rt_text = Path("config/csv/routing_tuples_cfg.csv").read_text(encoding="utf-8")
        wi_text = Path("config/csv/wide_isochrone_tuples_cfg.csv").read_text(encoding="utf-8")
        kpi_text = Path("config/csv/wide_daas_kpis_cfg.csv").read_text(encoding="utf-8")
        rm_text = Path("config/csv/road_magnets_cfg.csv").read_text(encoding="utf-8")
        ps_text = Path("config/csv/pyramid_strata_nms_cfg.csv").read_text(encoding="utf-8")
        for txt in (rt_text, wi_text, kpi_text, rm_text):
            assert "routing_stratum" in txt and "STRATUM_0_DISCRETE_POLE" in txt

        rt_rows, wi_rows, kpi_rows, rm_rows, ps_rows = (
            list(csv.DictReader([ln for ln in t.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
            for t in (rt_text, wi_text, kpi_text, rm_text, ps_text)
        )
        assert len(rt_rows) == 813 and len(wi_rows) == 813 and len(ps_rows) == 6
        rt_map, wi_map = {r["tuple_slug"]: r for r in rt_rows}, {r["tuple_slug"]: r for r in wi_rows}
        assert {k: (v["routing_stratum"], v["quota_group_slug"]) for k, v in rt_map.items()} == {k: (v["routing_stratum"], v["quota_group_slug"]) for k, v in wi_map.items()}

        strata_keys = ("STRATUM_0_DISCRETE_POLE", "STRATUM_1_PROXIMITY_R11", "STRATUM_2_QUARTER_R10", "STRATUM_3_CATCHMENT_R9", "STRATUM_0_NON_ROUTED")
        s0_p, s1_r11, s2_r10, s3_r9, s0_nr = ([r for r in rt_rows if r["routing_stratum"] == sk] for sk in strata_keys)
        assert (len(s0_p), len(s1_r11), len(s2_r10), len(s3_r9), len(s0_nr)) == (69, 35, 267, 22, 420)
        assert len({r["quota_group_slug"] for r in s0_p}) == 21
        assert all(r["enabled"] == "true" and int(r["knn_quota"]) >= 1 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "true" for r in s0_p)
        assert sum(1 for r in s0_p if r["enabled"] == "true") == 69 and sum(1 for r in s0_p if r["enabled"] == "false") == 0
        assert all(
            (int(r["knn_quota"]) == 1 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "true") if r["entity_role"] == "NMS_POLE"
            else (int(r["knn_quota"]) == 0 and wi_map[r["tuple_slug"]]["emit_individual_iso_cols"] == "false")
            for r in (*s1_r11, *s2_r10, *s3_r9, *s0_nr)
        )
        assert len(kpi_rows) == 75 and tuple(sum(1 for r in kpi_rows if r["routing_stratum"] == sk) for sk in strata_keys) == (50, 4, 7, 5, 9)
        active_wi_0_3 = [r for r in wi_rows if r["routing_stratum"] != "STRATUM_0_NON_ROUTED"]
        assert len(active_wi_0_3) == 393 and all(r["macro_feature_group"] != "NONE" for r in active_wi_0_3)
        assert sum(1 for r in rm_rows if r["routing_stratum"] == "STRATUM_0_DISCRETE_POLE") == 6 and sum(1 for r in rm_rows if r["routing_stratum"] == "STRATUM_0_NON_ROUTED") == 6
        assert all("rural_max_origins_res8" in r and "input_quota_groups_pipe" in r and "rel_res8_mean_floor" in r for r in ps_rows)
        assert all("is_macro_regional_target" in r and "canonical_cat_key" in r and "is_2d_terminal_node" in r for r in rt_rows)
        assert rt_map["highway_motorway_axis"]["canonical_cat_key"] == "highway_motorway_onramp"
        assert sum(1 for r in rt_rows if r["is_2d_terminal_node"] == "true") == 7
        for rail_slug in ("stop_sncf_opendata__stop_rail", "stop_ovapi_nl__stop_rail", "stop_delfi_de__stop_rail", "stop_mobiliteit_lu__stop_rail"):
            assert rt_map[rail_slug]["quota_group_slug"] == "sncb_rail" and rt_map[rail_slug]["canonical_cat_key"] == "sncb_rail" and rt_map[rail_slug]["is_2d_terminal_node"] == "true"
            assert wi_map[rail_slug]["quota_group_slug"] == "sncb_rail" and wi_map[rail_slug]["macro_feature_group"] == "macro_cat_public_transit"
        for lu_slug, exp_qg in (("stop_mobiliteit_lu__stop_bus", "stop_bus_any"), ("stop_mobiliteit_lu__stop_tram", "stop_tram_any")):
            assert rt_map[lu_slug]["primary_cat"] == "Mobiliteit_LU" and rt_map[lu_slug]["quota_group_slug"] == exp_qg and wi_map[lu_slug]["quota_group_slug"] == exp_qg
        gtfs_rows = list(csv.DictReader([ln for ln in Path("config/csv/gtfs_sources_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        assert {r["operator_name"] for r in gtfs_rows if r["enabled"] == "true"} == {"STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU", "SNCF_OpenData", "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE"}
        assert sum(1 for r in gtfs_rows if r["enabled"] == "false") == 0
        br_rows = list(csv.DictReader([ln for ln in Path("config/csv/brands_affluence_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]))
        assert sum(1 for r in br_rows if r["requires_brand_or_exact"] == "true") == 20

        bad_ps = self.tmp_path / "bad_pyramid_strata_nms_cfg.csv"
        bad_ps.write_text(ps_text.replace(",2.0,0.5,60,", ",2.0,0.0,60,", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-VAL-08\]"):
            PrepTargets0dPointProcessor(self.db, config={**self.config, "build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv": bad_ps.as_posix()}).load_cfg_csv_to_temp_table("build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv", "tmp_bad_ps_test")

        bad_rt = self.tmp_path / "bad_routing_tuples_cfg.csv"
        bad_rt.write_text(
            rt_text.replace(
                "poi_pharmacy_and_drug_store__pharmacy,POI,pharmacy_and_drug_store,pharmacy,STRATUM_0_DISCRETE_POLE,pharmacy,0D_POINT,SNAP_MAGNET_RES11,NONE,NONE,0,11,900:1200,600:2500,1200:4500,600:4500,2,0,false,true",
                "poi_pharmacy_and_drug_store__pharmacy,POI,pharmacy_and_drug_store,pharmacy,STRATUM_0_DISCRETE_POLE,pharmacy,0D_POINT,SNAP_MAGNET_RES11,NONE,NONE,0,11,900:1200,600:2500,1200:4500,600:4500,0,0,false,true",
            ),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match=r"\[REG-VAL-08\]"):
            PrepTargets0dPointProcessor(self.db, config={**self.config, "prep_targets_0d_point.routing_tuples_cfg_csv": bad_rt.as_posix()}).get_routing_tuples_0d_cfg()

        bad_wi = self.tmp_path / "bad_wide_isochrone_tuples_cfg.csv"
        bad_wi.write_text(
            wi_text.replace(
                "poi_cafe__cafe,POI,cafe,cafe,STRATUM_1_PROXIMITY_R11,nms_n1_retail_daily,true,true,false",
                "poi_cafe__cafe,POI,cafe,cafe,STRATUM_1_PROXIMITY_R11,nms_n1_retail_daily,true,true,true",
            ),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match=r"\[REG-VAL-08\]"):
            WideFeatureTableRes12Processor(self.db, config={**self.config, "build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv": bad_wi.as_posix()}).get_wide_isochrone_tuples_cfg()

        self.config["global.export_parquet"], self.config["global.metric_crs"] = True, "EPSG:3035"
        ov_root = self.tmp_path / "ov_v08"
        self.config.update({"global.overture_base_dir": ov_root.as_posix(), "ingest_overture_transit.overture_release": "2026-11-18.0", "ingest_overture_transit.overture_source_dataset": "brussels", "global.active_toi": "test_val08"})
        ov_morph, ov_rt = ov_root / "2026-11-18.0" / "brussels" / "derived" / "morphology", ov_root / "2026-11-18.0" / "brussels" / "derived" / "routing"
        c12_u, c12_r = int(h3_int.latlng_to_cell(50.812, 4.355, 12)), int(h3_int.latlng_to_cell(50.650, 4.100, 12))
        c11_u, c10_u, c9_u, c8_u = (int(h3_int.cell_to_parent(c12_u, r)) for r in (11, 10, 9, 8))
        c11_r, c10_r, c9_r, c8_r = (int(h3_int.cell_to_parent(c12_r, r)) for r in (11, 10, 9, 8))
        mag_u, mag_r = hex(c12_u)[2:], hex(c12_r)[2:]

        run_dir = self.tmp_path / "data" / "runs" / "ISO_VAL08_TEST"
        gtfs_dir, daas_dir, bp_dir = (get_stage_run_dir(self.config, run_dir, s) for s in ("enrich_gtfs_layer_res12", "build_daas_index_res12", "backprop_tt_edges_res12"))
        for d in (ov_morph, ov_rt, gtfs_dir, daas_dir, bp_dir):
            d.mkdir(parents=True, exist_ok=True)

        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        self.given_table(
            "mock_v08_orig", v3.get_contract("ov_origins_res11"),
            [
                {"origin_res11": f"{c11_u}::BIGINT", "anchor_res12": f"{c12_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "2::SMALLINT", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"origin_res11": f"{c11_r}::BIGINT", "anchor_res12": f"{c12_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "3904000.0", "y_3812": "3077000.0", "lon": "4.100", "lat": "50.650"},
            ],
        )
        self.db.execute(f"COPY mock_v08_orig TO '{(ov_rt / 'ov_origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v08_map", v3.get_contract("ov_origin_res12_to_res11_map"),
            [
                {"h3_res12": f"{c12_u}::BIGINT", "origin_res11": f"{c11_u}::BIGINT", "anchor_res12": f"{c12_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
                {"h3_res12": f"{c12_r}::BIGINT", "origin_res11": f"{c11_r}::BIGINT", "anchor_res12": f"{c12_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
            ],
        )
        self.db.execute(f"COPY mock_v08_map TO '{(ov_rt / 'ov_origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_v08_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{mag_u}'", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res10": f"{c10_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT", "h3_res8": f"{c8_u}::BIGINT", "anchor_res11_h3_res12": f"{c12_u}::BIGINT", "anchor_res9_h3_res12": f"{c12_u}::BIGINT", "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'", "road_class": "'residential'", "road_subclass": "'street'", "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "2::SMALLINT", "n_addresses": "2::SMALLINT", "n_pois": "12::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"},
                {"magnet_id": f"'{mag_r}'", "h3_res12": f"{c12_r}::BIGINT", "h3_res11": f"{c11_r}::BIGINT", "h3_res10": f"{c10_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT", "h3_res8": f"{c8_r}::BIGINT", "anchor_res11_h3_res12": f"{c12_r}::BIGINT", "anchor_res9_h3_res12": f"{c12_r}::BIGINT", "div_hash_id": "43::BIGINT", "segment_id": "'seg_2'", "road_class": "'residential'", "road_subclass": "'street'", "has_tram": "FALSE", "has_bus": "TRUE", "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "1::SMALLINT", "n_addresses": "1::SMALLINT", "n_pois": "4::SMALLINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(3904000 3077000)'))::GEOMETRY('EPSG:3035')"},
            ],
        )
        self.db.execute(f"COPY mock_v08_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        feat_rows: List[Dict[str, Any]] = [
            {"entity_id": "'poi_s0_pharm'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "name_fr": "'Pharmacie'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'stop_mob_lux'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'Mobiliteit_LU'", "secondary_cat": "'stop_rail'", "tuple_slug": "'stop_mobiliteit_lu__stop_rail'", "name_fr": "'Gare de Luxembourg'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'stop_sncf_off'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'SNCF_OpenData'", "secondary_cat": "'stop_rail'", "tuple_slug": "'stop_sncf_opendata__stop_rail'", "name_fr": "'Gare SNCF Differee'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_s1_cafe'", "entity_role": "'POI'", "primary_cat": "'cafe'", "secondary_cat": "'cafe'", "tuple_slug": "'poi_cafe__cafe'", "name_fr": "'Delhaize Cafe'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_s2_bank'", "entity_role": "'POI'", "primary_cat": "'bank_or_credit_union'", "secondary_cat": "'bank'", "tuple_slug": "'poi_bank_or_credit_union__bank'", "name_fr": "'BNP'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'bld_hosp_corrob'", "entity_role": "'BUILDING'", "primary_cat": "'medical'", "secondary_cat": "'hospital'", "tuple_slug": "'bld_medical__hospital'", "has_name": "TRUE", "name_fr": "'CHU'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_hosp_ok'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Site Medical'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"},
            {"entity_id": "'poi_hosp_uncorrob'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Cabinet X'", "magnet_id": f"'{mag_r}'", "magnet_ids": f"['{mag_r}']::VARCHAR[]", "h3_res12": f"{c12_r}::BIGINT", "h3_res11": f"{c11_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT"},
            *(
                {"entity_id": f"'poi_u_ret_{idx}'", "entity_role": "'POI'", "primary_cat": "'casual_eatery'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_casual_eatery__bakery'", "name_fr": "'Delhaize Proxy'", "magnet_id": f"'{mag_u}'", "magnet_ids": f"['{mag_u}']::VARCHAR[]", "h3_res12": f"{c12_u}::BIGINT", "h3_res11": f"{c11_u}::BIGINT", "h3_res9": f"{c9_u}::BIGINT"}
                for idx in range(8)
            ),
            *(
                {"entity_id": f"'poi_r_ret_{idx}'", "entity_role": "'POI'", "primary_cat": "'casual_eatery'", "secondary_cat": "'bakery'", "tuple_slug": "'poi_casual_eatery__bakery'", "name_fr": "'Boulangerie Village'", "magnet_id": f"'{mag_r}'", "magnet_ids": f"['{mag_r}']::VARCHAR[]", "h3_res12": f"{c12_r}::BIGINT", "h3_res11": f"{c11_r}::BIGINT", "h3_res9": f"{c9_r}::BIGINT"}
                for idx in range(4)
            ),
        ]
        self.given_table("mock_v08_feat", ParquetContractValidator.get_super_magnet_features_contract(), feat_rows)
        self.db.execute(f"COPY mock_v08_feat TO '{(ov_morph / 'ov_super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_pyramid_poles_nms(self.config, run_dir, "build_pyramid_poles_nms", {"enrich_gtfs_layer_res12": gtfs_dir, "build_daas_index_res12": daas_dir})
        pyr_dir = get_stage_run_dir(self.config, run_dir, "build_pyramid_poles_nms")
        pq_scores, pq_poles, rep_pyr = pyr_dir / "magnet_pyramid_scores_res12.parquet", pyr_dir / "elected_nms_poles_res11.parquet", pyr_dir / "reports" / "01_report_pyramid_ring3_and_nms_poles.txt"
        assert pq_scores.exists() and pq_poles.exists() and rep_pyr.exists()
        regimes = {
            str(r[0]): (str(r[1]), int(r[2]))
            for r in self.db.execute(f"SELECT selection_regime, pole_stratum_slug, target_res11 FROM read_parquet('{pq_poles.as_posix()}') WHERE pole_stratum_slug = 'nms_n1_retail_daily'").fetchall()
        }
        assert "URBAN_ABS" in regimes and "RURAL_REL_RES8" in regimes and regimes["URBAN_ABS"][1] == c11_u and regimes["RURAL_REL_RES8"][1] == c11_r
        rep_pyr_txt = rep_pyr.read_text(encoding="utf-8")
        assert all(tag in rep_pyr_txt for tag in ("DISTRIBUTION_PYRAMID_RING3_SCORES", "BENCHMARK_NMS_K3_THRESHOLD_REGIMES", "AUDIT_ORIGIN_RES11_ANCHOR_ATTACHMENT"))

        self.config["global.active_countries"] = ["*", "BE", "LU"]
        run_prep_targets_0d_point(self.config, run_dir, "prep_targets_0d_point", {"enrich_gtfs_layer_res12": gtfs_dir, "build_pyramid_poles_nms": pyr_dir})
        t0d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")
        t0d_rows = self.db.execute(f"SELECT entity_id, tuple_slug FROM read_parquet('{(t0d_dir / 'targets_0d_point_res11.parquet').as_posix()}')").fetchall()
        t0d_ids, t0d_slugs = {str(r[0]) for r in t0d_rows}, {str(r[1]) for r in t0d_rows}
        assert {"poi_pharmacy_and_drug_store__pharmacy", "nms_n1_retail_daily", "stop_mobiliteit_lu__stop_rail", "poi_hospital__hospital"}.issubset(t0d_slugs)
        assert "poi_hosp_ok" in t0d_ids and "poi_hosp_uncorrob" not in t0d_ids and "to_json(" not in Path("core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql").read_text(encoding="utf-8")
        assert "stop_sncf_opendata__stop_rail" not in t0d_slugs and "poi_cafe__cafe" not in t0d_slugs and "poi_bank_or_credit_union__bank" not in t0d_slugs
        assert "CROSS_MATRIX_LEVEL_STRATUM_FUNCTIONAL_GROUPS" in (t0d_dir / "reports" / "01_report_targets_0d_colocation_and_hygiene.txt").read_text(encoding="utf-8")

        self.given_table(
            "mock_v08_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12_u}::BIGINT", "target_res12": f"{c12_u}::BIGINT", "mode": f"'{m}'", "travel_time_sec": f"{tt}::SMALLINT", "network_dist_m": "80"}
                for m, tt in (("pedestrian", 60), ("bicycle", 30), ("auto", 20))
            ],
        )
        self.db.execute(f"COPY mock_v08_edges TO '{(bp_dir / 'res12_tt_edges.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_wide_feature_table_res12(
            self.config, run_dir, "build_wide_feature_table_res12",
            {"enrich_gtfs_layer_res12": gtfs_dir, "build_daas_index_res12": daas_dir, "build_pyramid_poles_nms": pyr_dir, "prep_targets_0d_point": t0d_dir, "backprop_tt_edges_res12": bp_dir},
        )
        pq_cnt = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet"
        cnt_cols = {str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_cnt.as_posix()}')").fetchall()}
        for col in ("poi_pharmacy_and_drug_store__pharmacy_local_count", "poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian_count", "nms_n1_retail_daily_5m_pedestrian_count", "poi_cafe__cafe_local_count", "poi_bank_or_credit_union__bank_local_count"):
            assert col in cnt_cols
        assert "poi_cafe__cafe_5m_pedestrian_count" not in cnt_cols and "poi_bank_or_credit_union__bank_5m_pedestrian_count" not in cnt_cols
        nms_val = self.db.execute(f"SELECT MAX(nms_n1_retail_daily_5m_pedestrian_count) FROM read_parquet('{pq_cnt.as_posix()}')").fetchone()
        assert nms_val is not None and int(nms_val[0]) >= 10
        proc_52 = WideFeatureTableRes12Processor(self.db, config=self.config)
        proc_52._prepare_tuples_and_spine("mock_v08_idx", "mock_v08_feat", origins_res11_expr="mock_v08_orig", origin_map_expr="mock_v08_map")
        self.db.execute(proc_52.render_sql(Path("core/sql/build_wide_feature_table_res12/04_prepare_res9_targets.sql").read_text(encoding="utf-8"), magnet_features_expr="mock_v08_feat", targets_0d_expr="tmp_empty_52_t0d", targets_1d_expr="tmp_empty_52_t1d", targets_2d_s1_expr="tmp_empty_52_t2d_s1", targets_2d_sn_expr="tmp_empty_52_t2d_sn", elected_poles_expr="tmp_empty_52_epoles"))
        hosp_r9 = self.db.execute("SELECT COUNT(*) FROM tmp_wide12_res9_single_agg s JOIN tmp_wide12_selected_tuples t ON s.slug_idx = t.slug_idx WHERE t.tuple_slug = 'poi_hospital__hospital'").fetchone()
        assert hosp_r9 == (0,)
