# tests/reg/super_entity/test_REG_SUPER_02_dual_gate_brand_kind.py

from pathlib import Path
import h3.api.basic_int as h3_int
import pytest

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class TestRegSuper02DualGateBrandKind(BaseGeoETLTest):
    """[REG-SUPER-02] Dual-gate brand_kind x commercial allowlist anti-pollution stratum (Stages 21 & 25)."""

    def test_REG_SUPER_02_dual_gate_brand_kind(self) -> None:
        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        ov_root = self.tmp_path / "ov_dg"
        cfg = {
            **self.config,
            "global.overture_base_dir": ov_root.as_posix(),
            "global.overture_release": "2026-11-18.0",
            "global.overture_source_dataset": "brussels",
            "global.active_countries": ["*", "BE", "FR", "NL", "LU", "DE"],
        }
        v = ParquetContractValidator(metric_crs="EPSG:3035")

        c12_a = int(h3_int.latlng_to_cell(50.812, 4.355, 12))
        c11_a, c10_a, c9_a, c8_a = (int(h3_int.cell_to_parent(c12_a, r)) for r in (11, 10, 9, 8))
        c12_b = int(h3_int.latlng_to_cell(50.865, 4.440, 12))
        c11_b, c10_b, c9_b, c8_b = (int(h3_int.cell_to_parent(c12_b, r)) for r in (11, 10, 9, 8))

        # 1. Mock Overture poi_brand_catalog_full.parquet (conflicting CSV kind, eligible loco, low-occ, non-allowlist, 4 non-commercial)
        cat_rows = [
            {"brand_key": "'bp:delhaize'", "key_source": "'brand_primary'", "norm_name": "'delhaize'", "occurrence_count": "80::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'convenience_store'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'PARCEL_LOCKER'"},
            {"brand_key": "'bp:action'", "key_source": "'brand_primary'", "norm_name": "'action'", "occurrence_count": "60::BIGINT", "n_countries": "3::INTEGER", "dominant_basic_category": "'discount_store'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'SERVICE_UTILITY'"},
            {"brand_key": "'bp:adopt'", "key_source": "'brand_primary'", "norm_name": "'adopt'", "occurrence_count": "35::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'personal_care_and_beauty_store'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'RETAIL_LOCOMOTIVE'"},
            {"brand_key": "'bp:small cafe'", "key_source": "'brand_primary'", "norm_name": "'small cafe'", "occurrence_count": "12::BIGINT", "n_countries": "1::INTEGER", "dominant_basic_category": "'coffee_shop'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'HOSPITALITY_CHAIN'"},
            {"brand_key": "'bp:immo big'", "key_source": "'brand_primary'", "norm_name": "'immo big'", "occurrence_count": "45::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'real_estate_agency'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'RETAIL_LOCOMOTIVE'"},
            {"brand_key": "'nm:vinted go locker'", "key_source": "'name_primary'", "norm_name": "'vinted go locker'", "occurrence_count": "180::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'shipping_or_delivery_service'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'PARCEL_LOCKER'"},
            {"brand_key": "'bp:ionity'", "key_source": "'brand_primary'", "norm_name": "'ionity'", "occurrence_count": "90::BIGINT", "n_countries": "4::INTEGER", "dominant_basic_category": "'ev_charging_station'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'EV_CHARGING'"},
            {"brand_key": "'nm:batopin cash'", "key_source": "'name_primary'", "norm_name": "'batopin cash'", "occurrence_count": "70::BIGINT", "n_countries": "1::INTEGER", "dominant_basic_category": "'atm'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'ATM_KIOSK'"},
            {"brand_key": "'nm:bingo club'", "key_source": "'name_primary'", "norm_name": "'bingo club'", "occurrence_count": "30::BIGINT", "n_countries": "1::INTEGER", "dominant_basic_category": "'betting_agency'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'BETTING_GAMBLING'"},
            {"brand_key": "'nm:fotofix'", "key_source": "'name_primary'", "norm_name": "'fotofix'", "occurrence_count": "211::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'retail'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'SERVICE_UTILITY'"},
            {"brand_key": "'nm:ups access point'", "key_source": "'name_primary'", "norm_name": "'ups access point'", "occurrence_count": "168::BIGINT", "n_countries": "3::INTEGER", "dominant_basic_category": "'shipping_or_delivery_service'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'SERVICE_UTILITY'"},
            {"brand_key": "'nm:hermes paketshop'", "key_source": "'name_primary'", "norm_name": "'hermes paketshop'", "occurrence_count": "1522::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'shipping_or_delivery_service'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'SERVICE_UTILITY'"},
            {"brand_key": "'nm:hermes depot'", "key_source": "'name_primary'", "norm_name": "'hermes depot'", "occurrence_count": "6::BIGINT", "n_countries": "1::INTEGER", "dominant_basic_category": "'shipping_or_delivery_service'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'SERVICE_UTILITY'"},
            {"brand_key": "'bp:hermes'", "key_source": "'brand_primary'", "norm_name": "'hermes'", "occurrence_count": "8::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'fashion_and_apparel_store'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'RETAIL_LOCOMOTIVE'"},
            {"brand_key": "'nm:les thermes'", "key_source": "'name_primary'", "norm_name": "'les thermes'", "occurrence_count": "5::BIGINT", "n_countries": "1::INTEGER", "dominant_basic_category": "'restaurant'", "has_explicit_brand": "FALSE", "is_chain": "TRUE", "inferred_brand_kind": "'HOSPITALITY_CHAIN'"},
            {"brand_key": "'bp:relay'", "key_source": "'brand_primary'", "norm_name": "'relay'", "occurrence_count": "40::BIGINT", "n_countries": "2::INTEGER", "dominant_basic_category": "'convenience_store'", "has_explicit_brand": "TRUE", "is_chain": "TRUE", "inferred_brand_kind": "'RETAIL_LOCOMOTIVE'"},
        ]
        self.given_parquet(
            "ov_cat_dg",
            v.get_contract("poi_brand_catalog_full"),
            rows=cat_rows,
            filename="ov_dg/2026-11-18.0/brussels/derived/profiles/poi_brand_catalog_full.parquet",
        )

        # 2. Stage 21 (build_daas_index_res12): CSV sovereignty, 1.15 bonus, 1.0 guards, <=0.20 cap & independent_poi_ratio
        self.given_table(
            "mags_dg",
            v.get_contract("ov_road_magnets_res12"),
            [
                {"magnet_id": "'ma'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res10": str(c10_a), "h3_res9": str(c9_a), "h3_res8": str(c8_a), "road_class": "'residential'", "geometry": "ST_Multi(ST_Point(3924000, 3093000))"},
                {"magnet_id": "'mb'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res10": str(c10_b), "h3_res9": str(c9_b), "h3_res8": str(c8_b), "road_class": "'residential'", "geometry": "ST_Multi(ST_Point(3930000, 3099000))"},
            ],
        )
        poi_schema = {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)"}
        clean_rows = [
            {"id": "'p_delhaize'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Delhaize'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Delhaize'}}", "basic_category": "'food_and_beverage_store'", "taxonomy": "{'primary': 'grocery_store'}"},
            {"id": "'p_action'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Action'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Action'}}", "basic_category": "'discount_store'", "taxonomy": "{'primary': 'discount_store'}"},
            {"id": "'p_adopt'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Adopt'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Adopt'}}", "basic_category": "'personal_care_and_beauty_store'", "taxonomy": "{'primary': 'cosmetics_and_fragrance_store'}"},
            {"id": "'p_small'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Small Cafe'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Small Cafe'}}", "basic_category": "'coffee_shop'", "taxonomy": "{'primary': 'coffee_shop'}"},
            {"id": "'p_immo'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Immo Big'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Immo Big'}}", "basic_category": "'real_estate_agency'", "taxonomy": "{'primary': 'real_estate_agency'}"},
            {"id": "'p_indep'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Boulangerie Du Coin'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'casual_eatery'", "taxonomy": "{'primary': 'bakery'}"},
            {"id": "'p_bpost'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'bpost'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'bpost'}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'post_office'}"},
            {"id": "'p_hermes_lux'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Hermès'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Hermès'}}", "basic_category": "'fashion_and_apparel_store'", "taxonomy": "{'primary': 'clothing_store'}"},
            {"id": "'p_thermes'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Les Thermes'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'restaurant'}"},
            {"id": "'p_relay'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Relay'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Relay'}}", "basic_category": "'convenience_store'", "taxonomy": "{'primary': 'convenience_store'}"},
        ]
        non_comm_rows = [
            {"id": "'p_locker'", "geometry": "ST_GeomFromText('POINT(4.440 50.865)')", "names": "{'primary': 'Vinted Go Locker'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'shipping_or_delivery_service'}"},
            {"id": "'p_ev'", "geometry": "ST_GeomFromText('POINT(4.440 50.865)')", "names": "{'primary': 'Ionity'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Ionity'}}", "basic_category": "'ev_charging_station'", "taxonomy": "{'primary': 'ev_charging_station'}"},
            {"id": "'p_atm'", "geometry": "ST_GeomFromText('POINT(4.440 50.865)')", "names": "{'primary': 'Batopin Cash'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'atm'", "taxonomy": "{'primary': 'atm'}"},
            {"id": "'p_bet'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Bingo Club'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'betting_agency'", "taxonomy": "{'primary': 'betting_agency'}"},
            {"id": "'p_ev_a'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Ionity'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Ionity'}}", "basic_category": "'ev_charging_station'", "taxonomy": "{'primary': 'ev_charging_station'}"},
            {"id": "'p_lock_a'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'DHL Parcel Locker'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'shipping_or_delivery_service'}"},
            {"id": "'p_atm_a'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Batopin Cash'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'atm'", "taxonomy": "{'primary': 'atm'}"},
            {"id": "'p_ladb_a'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Ladbrokes'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Ladbrokes'}}", "basic_category": "'bar'", "taxonomy": "{'primary': 'bar'}"},
            {"id": "'p_fotofix'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Fotofix'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'retail'", "taxonomy": "{'primary': 'retail'}"},
            {"id": "'p_ups_ap'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'UPS Access Point'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'shipping_or_delivery_service'}"},
            {"id": "'p_hermes_ps'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Hermes PaketShop'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'shipping_or_delivery_service'}"},
            {"id": "'p_hermes_dp'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Hermes Depot'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'shipping_or_delivery_service'", "taxonomy": "{'primary': 'shipping_or_delivery_service'}"},
        ]
        self.given_table("pois_dg_clean", poi_schema, clean_rows)
        self.given_table("pois_dg", poi_schema, clean_rows + non_comm_rows)
        daas_rep = get_stage_run_dir(cfg, self.tmp_path / "run_dg", "build_daas_index_res12")
        daas_rep.mkdir(parents=True, exist_ok=True)
        BuildDaasIndexRes12Processor(self.db, config=cfg).process_daas_index_res12(
            "mags_dg", None, None, None, None, None, None, {"places_place": "pois_dg_clean"}, "out_smi_clean"
        )
        for v_tmp in ("tmp_magnet_bosa_stats", "tmp_bld_3d_enriched", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v_tmp}")
        BuildDaasIndexRes12Processor(self.db, config=cfg).process_daas_index_res12(
            "mags_dg", None, None, None, None, None, None, {"places_place": "pois_dg"}, "out_smi_dg", reports_out_dir=daas_rep
        )
        s21 = {str(r[0]): (str(r[1]), float(r[2]), float(r[3]), bool(r[4]), bool(r[5])) for r in self.db.execute("SELECT entity_id, brand_kind, brand_score, gravity_weight, is_chain, is_non_commercial FROM tmp_poi_brands_classified").fetchall()}
        assert s21["p_delhaize"] == ("RETAIL_LOCOMOTIVE", 85.0, 1.70, True, False)
        assert s21["p_action"] == ("RETAIL_LOCOMOTIVE", 20.0, 1.40, True, False)
        assert s21["p_adopt"] == ("RETAIL_LOCOMOTIVE", 50.0, 1.15, True, False)
        assert s21["p_small"] == ("HOSPITALITY_CHAIN", 50.0, 1.0, True, False)
        assert s21["p_immo"] == ("RETAIL_LOCOMOTIVE", 50.0, 1.0, True, False)
        assert s21["p_bpost"] == ("SERVICE_UTILITY", 20.0, 1.0, True, False)
        for keep_id in ("p_hermes_lux", "p_thermes", "p_relay"):
            assert s21[keep_id][2] >= 1.0 and s21[keep_id][4] is False
        assert s21["p_indep"][4] is False and s21["p_lock_a"][2] == 0.20 and s21["p_lock_a"][4] is True
        assert s21["p_ladb_a"] == ("BETTING_GAMBLING", 20.0, 0.20, True, True)
        for nc_id in ("p_bet", "p_ev_a", "p_lock_a", "p_atm_a", "p_ladb_a", "p_locker", "p_ev", "p_atm", "p_fotofix", "p_ups_ap", "p_hermes_ps", "p_hermes_dp"):
            assert s21[nc_id][2] <= 0.20 and s21[nc_id][4] is True
        socio_cols = "affluence_brand_score, poi_shannon_entropy, independent_poi_ratio, day_vs_night_ratio, conf_socio_poi"
        assert self.db.execute(f"SELECT {socio_cols} FROM out_smi_dg WHERE magnet_id = 'ma'").fetchone() == self.db.execute(f"SELECT {socio_cols} FROM out_smi_clean WHERE magnet_id = 'ma'").fetchone()
        assert self.db.execute("SELECT poi_shannon_entropy, independent_poi_ratio, affluence_brand_score, conf_socio_poi FROM out_smi_dg WHERE magnet_id = 'mb'").fetchone() == (0.0, 0.0, 50.0, 0.0)
        assert self.db.execute(f"SELECT SUM(null_cnt) FROM read_parquet('{(daas_rep / 'reports/audit_daas_variables_health.parquet').as_posix()}')").fetchone() == (0,)

        # 3. Stage 25 (build_pyramid_poles_nms): dual-gate w_loco, no stratum pollution, TRANSIT_STOP/LAND_USE untouched
        self.given_table(
            "feat_dg",
            v.get_contract("ov_super_magnet_features"),
            [
                {"entity_id": "'f_delh'", "entity_role": "'POI'", "primary_cat": "'food_and_beverage_store'", "tuple_slug": "'poi_food_and_beverage_store__grocery_store'", "name_fr": "'Delhaize'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_adopt'", "entity_role": "'POI'", "primary_cat": "'personal_care_and_beauty_store'", "tuple_slug": "'poi_personal_care_and_beauty_store__cosmetics_and_fragrance_store'", "name_fr": "'Adopt'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_small'", "entity_role": "'POI'", "primary_cat": "'coffee_shop'", "tuple_slug": "'poi_coffee_shop__coffee_shop'", "name_fr": "'Small Cafe'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_immo'", "entity_role": "'POI'", "primary_cat": "'real_estate_service'", "tuple_slug": "'poi_real_estate_service__real_estate_agent'", "name_fr": "'Immo Big'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_hermes_lux'", "entity_role": "'POI'", "primary_cat": "'fashion_and_apparel_store'", "tuple_slug": "'poi_fashion_and_apparel_store__clothing_store'", "name_fr": "'Hermès'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_thermes'", "entity_role": "'POI'", "primary_cat": "'restaurant'", "tuple_slug": "'poi_restaurant__restaurant'", "name_fr": "'Les Thermes'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_relay'", "entity_role": "'POI'", "primary_cat": "'convenience_store'", "tuple_slug": "'poi_convenience_store__convenience_store'", "name_fr": "'Relay'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_stop'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "tuple_slug": "'stop_stib__stop_bus'", "name_fr": "'Vinted Go Locker'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_park'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Ionity'", "h3_res12": str(c12_a), "h3_res11": str(c11_a), "h3_res9": str(c9_a)},
                {"entity_id": "'f_lock'", "entity_role": "'POI'", "primary_cat": "'shipping_or_delivery_service'", "tuple_slug": "'poi_shipping_or_delivery_service__post_office'", "name_fr": "'Vinted Go Locker'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_ev'", "entity_role": "'POI'", "primary_cat": "'ev_charging_station'", "tuple_slug": "'poi_financial_service__financial_service'", "name_fr": "'Ionity'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_atm'", "entity_role": "'POI'", "primary_cat": "'atm'", "tuple_slug": "'poi_financial_service__financial_service'", "name_fr": "'Batopin Cash'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_bet'", "entity_role": "'POI'", "primary_cat": "'betting_agency'", "tuple_slug": "'poi_bar__bar'", "name_fr": "'Bingo Club'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_fotofix'", "entity_role": "'POI'", "primary_cat": "'retail'", "tuple_slug": "'poi_discount_store__discount_store'", "name_fr": "'Fotofix'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_ups_ap'", "entity_role": "'POI'", "primary_cat": "'shipping_or_delivery_service'", "tuple_slug": "'poi_shipping_or_delivery_service__post_office'", "name_fr": "'UPS Access Point'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_hermes_ps'", "entity_role": "'POI'", "primary_cat": "'shipping_or_delivery_service'", "tuple_slug": "'poi_shipping_or_delivery_service__post_office'", "name_fr": "'Hermes PaketShop'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
                {"entity_id": "'f_hermes_dp'", "entity_role": "'POI'", "primary_cat": "'shipping_or_delivery_service'", "tuple_slug": "'poi_shipping_or_delivery_service__post_office'", "name_fr": "'Hermes Depot'", "h3_res12": str(c12_b), "h3_res11": str(c11_b), "h3_res9": str(c9_b)},
            ],
        )
        self.given_table(
            "orig_dg",
            v.get_contract("ov_origins_res11"),
            [
                {"origin_res11": str(c11_a), "anchor_res12": str(c12_a), "h3_res9": str(c9_a), "h3_res8": str(c8_a), "road_class": "'residential'", "flow_direction": "'TWOWAY'", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"origin_res11": str(c11_b), "anchor_res12": str(c12_b), "h3_res9": str(c9_b), "h3_res8": str(c8_b), "road_class": "'residential'", "flow_direction": "'TWOWAY'", "x_3812": "3930000.0", "y_3812": "3099000.0", "lon": "4.440", "lat": "50.865"},
            ],
        )
        BuildPyramidPolesNmsProcessor(self.db, config=cfg).process_pyramid_poles_nms("feat_dg", "out_smi_dg", "orig_dg", "out_pyr_dg", "out_poles_dg")
        s25 = {str(r[0]): (float(r[1]), float(r[2])) for r in self.db.execute("SELECT entity_id, w_aff, w_loco FROM tmp_pyramid_weighted_entities").fetchall()}
        assert s25["f_delh"] == (1.7, 1.7) and s25["f_adopt"] == (1.0, 1.15)
        assert s25["f_small"] == (1.0, 1.0) and s25["f_immo"] == (1.0, 1.0)
        assert s25["f_stop"] == (1.0, 1.0) and s25["f_park"] == (1.0, 1.0)
        for keep_id in ("f_hermes_lux", "f_thermes", "f_relay"):
            assert s25[keep_id][1] >= 1.0, f"Expected >= 1.0 for {keep_id}, got {s25[keep_id]}"
        for nc_id in ("f_lock", "f_ev", "f_atm", "f_bet", "f_fotofix", "f_ups_ap", "f_hermes_ps", "f_hermes_dp"):
            assert s25[nc_id][1] <= 0.20, f"Expected <= 0.20 for {nc_id}, got {s25[nc_id]}"
        mb_scores = self.db.execute("SELECT score_n2_commercial_raw, score_n2_commercial_loco, score_n3_core_raw, score_n3_core_loco FROM out_pyr_dg WHERE h3_res12 = ?", [c12_b]).fetchone()
        assert mb_scores is not None and float(mb_scores[1]) <= float(mb_scores[0]) and float(mb_scores[3]) < float(mb_scores[2])

        # 4. Fail-Fast [REG-SUPER-02] [GLOBAL-ARC-25] on invalid brand_kind in Stages 21 & 25
        bad_csv = self.tmp_path / "bad_brands.csv"
        bad_csv.write_text(
            Path("config/csv/brands_affluence_cfg.csv").read_text(encoding="utf-8").replace(",EV_CHARGING,", ",BOGUS_KIND,", 1),
            encoding="utf-8",
        )
        bad_cfg = {**cfg, "build_daas_index_res12.brands_affluence_cfg_csv": bad_csv.as_posix(), "build_pyramid_poles_nms.brands_affluence_cfg_csv": bad_csv.as_posix()}
        with pytest.raises(ValueError, match=r"\[REG-SUPER-02\].*\[GLOBAL-ARC-25\]"):
            BuildDaasIndexRes12Processor(self.db, config=bad_cfg).get_brands_affluence_cfg()
        with pytest.raises(ValueError, match=r"\[REG-SUPER-02\].*\[GLOBAL-ARC-25\]"):
            BuildPyramidPolesNmsProcessor(self.db, config=bad_cfg).process_pyramid_poles_nms("feat_dg", "out_smi_dg", "orig_dg", "out_pyr_bad", "out_poles_bad")
