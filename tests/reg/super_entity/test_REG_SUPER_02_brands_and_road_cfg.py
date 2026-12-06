# tests/reg/super_entity/test_REG_SUPER_02_brands_and_road_cfg.py

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper02BrandsAndRoadCfg(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-02] Validates UTF-8 brand word boundaries & homonym guards, Overture poi_brand_chains
    (wd:/bp:/nm:) & building_3d_calibration 3D typology, speed_limits mph->km/h + country defaults,
    and multilingual DE/NL/LB 0D hygiene.
    """

    def test_REG_SUPER_02_utf8_brand_boundaries_road_cfg_and_railway_poly(self) -> None:
        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        c9_row = self.db.execute("SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT, h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 12)::BIGINT FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)").fetchone()
        assert c9_row is not None
        true_c9, true_c8, true_c12 = int(c9_row[0]), int(c9_row[1]), int(c9_row[2])

        def to_wgs(wkt: str) -> str:
            return f"ST_Transform(ST_GeomFromText('{wkt}'), 'EPSG:3035', 'OGC:CRS84', true)"

        poi_specs = [
            ("p_animo", 3924015, 3093008, "Animo Studios", "department_store", "gift_shop", ""),
            ("p_medi", 3924018, 3093008, "Médi Vanderkindere", "doctors_office", "doctors_office", ""),
            ("p_proxi", 3924022, 3093008, "Proxiparking", "parking", "parking", ""),
            ("p_casa", 3924026, 3093008, "La Casa Pasta", "restaurant", "italian_restaurant", ""),
            ("p_ing", 3924030, 3093008, "ING Longchamp", "bank_or_credit_union", "bank", ""),
            ("p_farm", 3924034, 3093008, "Färm Uccle", "food_and_beverage_store", "supermarket", ""),
            ("p_action", 3924038, 3093008, "Action Uccle", "discount_store", "discount_store", "Action"),
            ("p_rehab", 3924045, 3093005, "Centre Rehab Uccle", "physical_medicine_and_rehabilitation", "physical_medicine_and_rehabilitation", ""),
            ("p_dominos", 3924020, 3093010, "Domino''s Pizza", "restaurant", "pizza_restaurant", ""),
            ("p_gamma_ok", 3924024, 3093010, "GAMMA Anderlecht", "hardware_home_and_garden_store", "hardware_store", ""),
            ("p_gamma_gt", 3924028, 3093010, "Gamma GT", "restaurant", "restaurant", ""),
            ("p_ladbrokes", 3924032, 3093010, "Ladbrokes.be", "bar", "bar", "Ladbrokes.be"),
            ("p_grosscos", 3924034, 3093010, "Großcos", "department_store", "gift_shop", ""),
            ("p_boeing", 3924036, 3093010, "Bœing", "department_store", "gift_shop", ""),
            ("p_fotofix", 3924016, 3093012, "Fotofix", "department_store", "gift_shop", ""),
            ("p_ups_ap", 3924019, 3093012, "UPS Access Point", "post_office", "post_office", ""),
            ("p_hermes_ps", 3924022, 3093012, "Hermes PaketShop", "post_office", "post_office", ""),
            ("p_hermes_lux", 3924025, 3093012, "Hermès Boutique", "fashion_and_apparel_store", "clothing_store", ""),
            ("p_thermes", 3924028, 3093012, "Domaine des Thermes", "restaurant", "restaurant", ""),
            ("p_relay", 3924031, 3093012, "Relay Gare", "convenience_store", "convenience_store", ""),
            ("p_basic_fit", 3924034, 3093012, "Basic Fit", "gym", "gym", ""),
            ("p_domino_s", 3924036, 3093012, "Domino s", "fast_food_restaurant", "fast_food_restaurant", ""),
            ("p_bras_plus", 3924038, 3093012, "Brasserie Plus", "restaurant", "restaurant", ""),
        ]
        self.given_table(
            "raw_poi_02",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "operating_status": "VARCHAR", "confidence": "DOUBLE"},
            rows=[
                {"id": f"'{pid}'", "geometry": to_wgs(f"POINT({x} {y})"), "names": f"{{'primary': '{nm}'}}", "brand": f"{{'wikidata': NULL, 'names': {{'primary': '{br}'}}}}", "basic_category": f"'{bc}'", "taxonomy": f"{{'primary': '{cat}'}}", "operating_status": "'open'", "confidence": "0.95"}
                for pid, x, y, nm, bc, cat, br in poi_specs
            ],
        )
        self.given_table(
            "raw_bld_02",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"},
            rows=[
                {"id": "'bld_rehab'", "geometry": to_wgs("POLYGON((3924040 3093000, 3924040 3093015, 3924055 3093015, 3924055 3093000, 3924040 3093000))"), "names": "{'primary': ''}", "subtype": "''", "class": "''"},
                {"id": "'bld_med_raw'", "geometry": to_wgs("POLYGON((3924056 3093000, 3924056 3093015, 3924065 3093015, 3924065 3093000, 3924056 3093000))"), "names": "{'primary': 'Clinique Raw'}", "subtype": "'medical'", "class": "''"},
            ],
        )
        self.given_table(
            "raw_lu_02",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"},
            rows=[
                {"id": "'lu_park'", "geometry": to_wgs("POLYGON((3924000 3093030, 3924080 3093030, 3924080 3093090, 3924000 3093090, 3924000 3093030))"), "names": "{'primary': 'Parc Brugmann'}", "subtype": "'park'", "class": "'park'"},
                {"id": "'lu_res_big'", "geometry": to_wgs("POLYGON((3924200 3093000, 3924300 3093000, 3924300 3093100, 3924200 3093100, 3924200 3093000))"), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'residential'"},
            ],
        )
        self.given_table(
            "raw_road_02",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR", "speed_limits": "STRUCT(max_speed STRUCT(value INTEGER, unit VARCHAR))[]", "road_surface": "STRUCT(value VARCHAR)[]"},
            rows=[
                {"id": "'seg_res_asphalt'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924065 3093000)"), "names": "{'primary': 'Rue A'}", "class": "'residential'", "subclass": "'street'", "speed_limits": "[{'max_speed': {'value': 30, 'unit': 'km/h'}}]", "road_surface": "[{'value': 'asphalt'}]"},
                {"id": "'seg_footway_paved'", "geometry": to_wgs("LINESTRING(3924000 3093002, 3924065 3093002)"), "names": "{'primary': ''}", "class": "'footway'", "subclass": "'footway'", "speed_limits": "[{'max_speed': {'value': 5, 'unit': 'km/h'}}]", "road_surface": "[{'value': 'paving_stones'}]"},
            ],
        )
        self.given_table("raw_addr_02", {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div_02", ParquetContractValidator.get_overture_division_bridge_contract(), [{"h3_cell": f"{true_c9}::BIGINT", "parent_h3_cell": f"{true_c8}::BIGINT", "hierarchy_level": "4", "division_id": "'d_be'", "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'"}])

        out_t = {
            "ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag",
            "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div",
            "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat",
            "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis",
        }
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology(
            {"transportation_segment": "raw_road_02", "base_land_use": "raw_lu_02", "buildings_building": "raw_bld_02", "addresses_address": "raw_addr_02", "places_place": "raw_poi_02"},
            "raw_div_02", {}, None, out_t,
        )
        bld_cats = {str(r[0]): (str(r[1]), str(r[2]), str(r[3])) for r in self.db.execute("SELECT entity_id, primary_cat, secondary_cat, tuple_slug FROM ov_b3d").fetchall()}
        assert bld_cats["bld_rehab"] == ("medical", "physical_medicine_and_rehabilitation", "bld_medical__physical_medicine_and_rehabilitation")
        assert bld_cats["bld_med_raw"] == ("medical", "unclassified", "bld_medical__unclassified")
        assert self.db.execute("SELECT COUNT(*) FROM ov_feat WHERE entity_id = 'lu_res_big'").fetchone() == (0,)

        daas_dir = get_stage_run_dir(self.config, self.tmp_path / "run_02", "build_daas_index_res12")
        daas_dir.mkdir(parents=True, exist_ok=True)
        proc_21 = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc_21.process_daas_index_res12(
            "ov_mag", None, "ov_feat", "ov_b3d", None, "raw_road_02", None,
            {"places_place": "raw_poi_02", "base_land_use": "raw_lu_02"}, "out_super_magnet_idx_02", reports_out_dir=daas_dir,
        )
        brand_tiers = {str(r[0]): (str(r[1]), float(r[2]), float(r[3]), bool(r[4])) for r in self.db.execute("SELECT brand_label, affluence_tier, brand_score, gravity_weight, is_chain FROM tmp_poi_brands_classified").fetchall()}
        for false_pos in ("Animo Studios", "Médi Vanderkindere", "La Casa Pasta", "Gamma GT", "Großcos", "Bœing", "Brasserie Plus"):
            assert brand_tiers[false_pos] == ("neutral", 50.0, 1.0, False)
        for util_rx in ("Proxiparking", "Fotofix", "UPS Access Point", "Hermes PaketShop"):
            assert brand_tiers[util_rx] == ("neutral", 50.0, 0.2, False)
        for safe_keep in ("Hermès Boutique", "Domaine des Thermes", "Relay Gare"):
            assert brand_tiers[safe_keep][2] >= 1.0
        assert brand_tiers["Action"] == ("discount", 20.0, 1.4, True) and brand_tiers["Domino's Pizza"] == ("discount", 20.0, 1.0, True) and brand_tiers["GAMMA Anderlecht"] == ("discount", 20.0, 1.4, True)
        assert brand_tiers["Basic Fit"] == ("premium", 85.0, 1.7, True) and brand_tiers["Domino s"] == ("discount", 20.0, 1.0, True)
        assert brand_tiers["Ladbrokes.be"] == ("discount", 20.0, 0.2, True) and brand_tiers["ING Longchamp"] == ("premium", 85.0, 1.7, True) and brand_tiers["Färm Uccle"] == ("premium", 85.0, 1.7, True)
        assert proc_21.get_daas_variables_cfg()["affluence_brand_score"]["aggregation_scope"] == "H3_RES10_RING3"
        assert self.db.execute("SELECT MAX(cobblestone_ratio), MAX(true_canopy_ratio) < 0.06 FROM out_super_magnet_idx_02").fetchone() == (0.0, True)

        # Overture profiles (poi_brand_chains wd:/bp:/nm:, building_3d_calibration), mph->km/h + country speeds & DE/LB 0D hygiene
        ov_root = self.tmp_path / "ov_prof_182"
        self.given_parquet("ov_ch_182", ParquetContractValidator.get_poi_brand_chains_contract(), rows=[{"brand_key": "'wd:Q483551'", "key_source": "'wikidata'", "brand_wikidata": "'Q483551'", "occurrence_count": "12::BIGINT", "is_chain": "TRUE"}, {"brand_key": "'bp:brand only'", "key_source": "'brand_primary'", "norm_name": "'brand only'", "occurrence_count": "6::BIGINT", "is_chain": "TRUE"}, {"brand_key": "'nm:local chain'", "key_source": "'name_primary'", "norm_name": "'local chain'", "occurrence_count": "5::BIGINT", "is_chain": "TRUE"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/profiles/poi_brand_chains.parquet")
        self.given_parquet("ov_b3d_182", ParquetContractValidator.get_building_3d_calibration_contract(), rows=[{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'residential'", "class": "'apartments'", "n_total_entities": "50::BIGINT", "med_floor_height_m": "2.99::DOUBLE"}, {"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'commercial'", "class": "'retail'", "n_total_entities": "50::BIGINT", "med_floor_height_m": "4.73::DOUBLE"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/profiles/building_3d_calibration.parquet")
        self.given_parquet("ov_div_182", ParquetContractValidator.get_overture_division_bridge_contract(), rows=[{"h3_cell": f"{true_c9}::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_be'", "country_iso2": "'BE'", "region_scope": "'BE-BRU'"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/divisions/division_h3_res9_bridge.parquet")
        self.given_table(
            "raw_poi_182",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)"},
            rows=[
                {"id": "'p_wd_only'", "geometry": to_wgs("POINT(3924030 3093008)"), "names": "{'primary': 'Solo Shop'}", "brand": "{'wikidata': 'Q483551', 'names': {'primary': NULL}}", "basic_category": "'retail'", "taxonomy": "{'primary': 'gift_shop'}"},
                {"id": "'p_nm_chain'", "geometry": to_wgs("POINT(3924032 3093008)"), "names": "{'primary': 'Local Chain'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'retail'", "taxonomy": "{'primary': 'gift_shop'}"},
                {"id": "'p_bp_chain'", "geometry": to_wgs("POINT(3924034 3093008)"), "names": "{'primary': 'Brand Only'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Brand Only'}}", "basic_category": "'retail'", "taxonomy": "{'primary': 'gift_shop'}"},
            ],
        )
        b3d_c = ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_building_3d_bosa_res12")
        self.given_table("bld3d_182_apt", b3d_c, rows=[{"entity_id": "'b_apt'", "h3_res9": f"{true_c9}::BIGINT", "primary_cat": "'residential'", "raw_subtype": "'residential'", "raw_class": "'apartments'", "area_2d_m2": "100.0::DOUBLE", "raw_height_m": "10.0::DOUBLE", "raw_floors": "NULL::INTEGER", "est_floors": "3.0::DOUBLE", "bld_3d_conf": "0.9::DOUBLE"}])
        self.given_table("bld3d_182_ret", b3d_c, rows=[{"entity_id": "'b_ret'", "h3_res9": f"{true_c9}::BIGINT", "primary_cat": "'commercial'", "raw_subtype": "'commercial'", "raw_class": "'retail'", "area_2d_m2": "100.0::DOUBLE", "raw_height_m": "10.0::DOUBLE", "raw_floors": "NULL::INTEGER", "est_floors": "3.0::DOUBLE", "bld_3d_conf": "0.9::DOUBLE"}])
        self.given_table(
            "raw_road_mph",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR", "speed_limits": "STRUCT(max_speed STRUCT(value INTEGER, unit VARCHAR))[]", "road_surface": "STRUCT(value VARCHAR)[]"},
            rows=[{"id": "'seg_mph'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924050 3093000)"), "names": "{'primary': 'MPH Rd'}", "class": "'primary'", "subclass": "'street'", "speed_limits": "[{'max_speed': {'value': 30, 'unit': 'mph'}}]", "road_surface": "[{'value': 'asphalt'}]"}],
        )
        cfg_182 = {**self.config, "global.overture_base_dir": ov_root.as_posix(), "global.overture_release": "2026-10-21.0", "global.overture_source_dataset": "ds_182", "global.active_countries": ["*", "BE", "FR", "NL", "LU", "DE"]}
        OvertureMorphologyStoreProcessor(self.db, config=cfg_182).process_overture_morphology(
            {"transportation_segment": "raw_road_mph", "base_land_use": "raw_lu_02", "buildings_building": "raw_bld_02", "addresses_address": "raw_addr_02", "places_place": "raw_poi_02"},
            "ov_div_182", {}, None, out_t,
        )
        assert self.db.execute("SELECT MAX(max_speed_kmh) FROM ov_topo WHERE segment_id = 'seg_mph'").fetchone() == (48,)
        p21_182 = BuildDaasIndexRes12Processor(self.db, config=cfg_182)
        for v in ("tmp_magnet_bosa_stats", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v}")
        p21_182.process_daas_index_res12("ov_mag", None, None, "bld3d_182_apt", None, "raw_road_mph", None, {"places_place": "raw_poi_182"}, "idx_182_apt")
        assert dict(self.db.execute("SELECT entity_id, is_chain FROM tmp_poi_brands_classified").fetchall()) == {"p_wd_only": True, "p_nm_chain": True, "p_bp_chain": True}
        r_apt = self.db.execute("SELECT MAX(floor_area_ratio_3d) FROM idx_182_apt").fetchone()
        for v in ("tmp_magnet_bosa_stats", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v}")
        p21_182.process_daas_index_res12("ov_mag", None, None, "bld3d_182_ret", None, "raw_road_mph", None, {"places_place": "raw_poi_182"}, "idx_182_ret")
        r_ret = self.db.execute("SELECT MAX(floor_area_ratio_3d) FROM idx_182_ret").fetchone()
        assert r_apt is not None and r_ret is not None and float(r_apt[0]) > float(r_ret[0])

        c11_row = self.db.execute("SELECT h3_to_parent_macro(?, 11)::BIGINT", [true_c12]).fetchone()
        assert c11_row is not None
        r11_id = int(c11_row[0])
        self.given_table("mf_hyg_182", ParquetContractValidator().get_contract("ov_super_magnet_features"), rows=[
            {"entity_id": "'h_de_bad'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Zahnarzt Krankenhaus'", "name_nl": "NULL"},
            {"entity_id": "'h_lb_ok'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Spidol'", "name_nl": "NULL"},
            {"entity_id": "'t_de_ok'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "NULL", "name_nl": "'Rathaus Eupen'"},
            {"entity_id": "'t_de_aussen'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Außenstelle Rathaus'", "name_nl": "NULL"},
        ])
        PrepTargets0dPointProcessor(self.db, config=cfg_182).process_targets_0d_point("mf_hyg_182", None, None, "out_t0d_182")
        assert {str(r[0]) for r in self.db.execute("SELECT entity_id FROM out_t0d_182").fetchall()} == {"h_lb_ok", "t_de_ok"}
