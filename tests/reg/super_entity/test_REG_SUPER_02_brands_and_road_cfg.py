# tests/reg/super_entity/test_REG_SUPER_02_brands_and_road_cfg.py

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_road_magnets_res12 import run as run_build_road_magnets_res12
from executors.exec_compute_local_nuisances_res12 import run as run_compute_local_nuisances_res12
from executors.exec_snap_facade_entities_res12 import run as run_snap_facade_entities_res12
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper02BrandsAndRoadCfg(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-02] Validates:
    1) UTF-8 word-boundary regex, homonym guard, requires_brand_or_exact, Stage 19 poi_imp, Stage 20 railway poly,
    2) Overture poi_brand_chains.parquet TOI-invariant is_chain (wd:/nm:), building_3d_calibration.parquet 3D typology,
    3) speed_limits mph->km/h + country_default_speeds_pipe (Stage 18 & 21), and multilingual DE/NL/LB 0D hygiene.
    """

    def test_REG_SUPER_02_utf8_brand_boundaries_road_cfg_and_railway_poly(self) -> None:
        register_core_spatial_udfs(self.db)
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()
        ent_dir, clip_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store"), get_stage_run_dir(self.config, run_dir, "build_entity_clipped_store")
        for d in (ent_dir, clip_dir):
            d.mkdir(parents=True, exist_ok=True)
        c9_row = self.db.execute("SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)").fetchone()
        assert c9_row is not None
        true_c9 = int(c9_row[0])

        poi_specs = [
            ("p_animo", 3924015, 3093008, "Animo Studios", "Animo Studios", "retail", "gift_shop", "", "1"),
            ("p_medi", 3924018, 3093008, "Médi Vanderkindere", "Médi Vanderkindere", "health_care", "doctors_office", "", "2"),
            ("p_proxi", 3924022, 3093008, "Proxiparking", "Proxiparking", "parking", "parking", "", "3"),
            ("p_casa", 3924026, 3093008, "La Casa Pasta", "La Casa Pasta", "restaurant", "italian_restaurant", "", "4"),
            ("p_ing", 3924030, 3093008, "ING Longchamp", "ING Longchamp", "financial_service", "bank_credit_union", "", "5"),
            ("p_farm", 3924034, 3093008, "Färm Uccle", "Färm Ukkel", "food_and_beverage_store", "supermarket", "", "6"),
            ("p_action", 3924038, 3093008, "Action Uccle", "Action Ukkel", "retail", "discount_store", "Action", "7"),
            ("p_rehab", 3924045, 3093005, "Centre Rehab Uccle", "Rehab Ukkel", "physical_medicine_and_rehabilitation", "physical_medicine_and_rehabilitation", "", "8"),
            ("p_dominos", 3924020, 3093010, "Domino''s Pizza", "Domino''s Pizza", "restaurant", "pizza_restaurant", "", "9"),
            ("p_gamma_ok", 3924024, 3093010, "GAMMA Anderlecht", "GAMMA Anderlecht", "hardware_home_and_garden_store", "hardware_store", "", "10"),
            ("p_gamma_gt", 3924028, 3093010, "Gamma GT", "Gamma GT", "restaurant", "restaurant", "", "11"),
            ("p_ladbrokes", 3924032, 3093010, "Ladbrokes.be", "Ladbrokes.be", "bar", "bar", "Ladbrokes.be", "12"),
            ("p_grosscos", 3924034, 3093010, "Großcos", "Großcos", "retail", "gift_shop", "", "13"),
            ("p_boeing", 3924036, 3093010, "Bœing", "Bœing", "retail", "gift_shop", "", "14"),
        ]
        self.given_master_table(
            "flt_poi_02",
            rows=[
                {"id": f"'{pid}'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": f"ST_Multi(ST_GeomFromText('POINT({x} {y})'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": f"{{'name': '{nfr}', 'basic_category': '{bc}', 'category': '{cat}', 'name_fr': '{nfr}', 'name_nl': '{nnl}', 'brand': '{br}', 'street': 'Rue A', 'number': '{num}', 'postcode': '1180'}}"}
                for pid, x, y, nfr, nnl, bc, cat, br, num in poi_specs
            ],
            resolutions=[8, 9], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_bld_02",
            rows=[
                {"id": "'bld_comm_1'", "entity_id": "'bld_comm'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093020, 3924020 3093020, 3924020 3093000, 3924000 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': '', 'class': ''}"},
                {"id": "'bld_rehab_1'", "entity_id": "'bld_rehab'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924040 3093000, 3924040 3093015, 3924055 3093015, 3924055 3093000, 3924040 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': 'unclassified', 'class': ''}"},
                {"id": "'bld_med_raw_1'", "entity_id": "'bld_med_raw'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924056 3093000, 3924056 3093015, 3924065 3093015, 3924065 3093000, 3924056 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Clinique Raw', 'subtype': 'medical', 'class': ''}"},
            ],
            resolutions=[8, 9], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_lu_02",
            rows=[
                {"id": "'lu_park'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093030, 3924080 3093030, 3924080 3093090, 3924000 3093090, 3924000 3093030))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Parc Brugmann', 'subtype': 'park', 'class': 'park', 'name_fr': 'Parc Brugmann', 'name_nl': 'Brugmannpark'}"},
                {"id": "'lu_rail_corridor'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924100 3093000, 3924120 3093000, 3924120 3093050, 3924100 3093050, 3924100 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Ligne 124 SNCB', 'subtype': 'transportation', 'class': 'railway', 'name_fr': 'Ligne 124 SNCB', 'name_nl': 'Spoorlijn 124'}"},
                {"id": "'lu_res_big'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924200 3093000, 3924300 3093000, 3924300 3093100, 3924200 3093100, 3924200 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': '', 'subtype': 'residential', 'class': 'residential', 'name_fr': '', 'name_nl': ''}"},
            ],
            resolutions=[8, 9], include_siblings=True, metric_crs="EPSG:3035",
        )
        road_contract = dict(ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=True, metric_crs="EPSG:3035"))
        road_contract["misc"] = "STRUCT(name VARCHAR, subtype VARCHAR, class VARCHAR, subclass VARCHAR, name_fr VARCHAR, name_nl VARCHAR, speed_limits STRUCT(max_speed STRUCT(value INTEGER, unit VARCHAR))[], road_surface STRUCT(value VARCHAR)[])"
        self.given_table(
            "flt_road_02", road_contract,
            rows=[
                {"id": "'seg_res_asphalt'", "entity_id": "'seg_res_asphalt'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093000, 3924065 3093000)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue A', 'subtype': 'road', 'class': 'residential', 'subclass': 'street', 'name_fr': 'Rue A', 'name_nl': 'Straat A', 'speed_limits': [{'max_speed': {'value': 30, 'unit': 'km/h'}}], 'road_surface': [{'value': 'asphalt'}]}"},
                {"id": "'seg_footway_paved'", "entity_id": "'seg_footway_paved'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093002, 3924065 3093002)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': '', 'subtype': 'road', 'class': 'footway', 'subclass': 'footway', 'name_fr': '', 'name_nl': '', 'speed_limits': [{'max_speed': {'value': 5, 'unit': 'km/h'}}], 'road_surface': [{'value': 'paving_stones'}]}"},
            ],
        )
        for tbl, fname in (("flt_bld_02", "buildings_building.parquet"), ("flt_lu_02", "base_land_use.parquet"), ("flt_addr", "addresses_address.parquet"), ("flt_poi_02", "places_place.parquet"), ("flt_road_02", "transportation_segment.parquet"), ("flt_route", "transit_route.parquet")):
            self.db.execute(f"UPDATE {tbl} SET h3_cell = {true_c9}::BIGINT, h3_res9 = [{true_c9}]::BIGINT[]")
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")
        stop_contract = dict(ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=True, metric_crs="EPSG:3035"))
        stop_contract["misc"] = "STRUCT(name VARCHAR, operator VARCHAR, route_type VARCHAR)"
        self.given_table("flt_stop_02", stop_contract, rows=[{"id": "'stop_no_op'", "entity_id": "'stop_no_op'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924030 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'transit'", "type": "'stop'", "misc": "{'name': 'Gare Test', 'operator': NULL, 'route_type': NULL}"}])
        self.db.execute(f"COPY flt_stop_02 TO '{(stage_dirs['filter_entity_store'] / 'transit_stop.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"UPDATE div_bridge SET h3_cell = {true_c9}::BIGINT")
        self.db.execute(f"COPY div_bridge TO '{(stage_dirs['derived_divisions'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_bld_02 TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_road_02 TO '{(clip_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")
        stage_dirs["build_entity_store"], stage_dirs["build_entity_clipped_store"] = ent_dir, clip_dir

        run_build_road_magnets_res12(self.config, run_dir, "build_road_magnets_res12", stage_dirs)
        stage_dirs["build_road_magnets_res12"] = rm_dir = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")
        run_snap_facade_entities_res12(self.config, run_dir, "snap_facade_entities_res12", stage_dirs)
        stage_dirs["snap_facade_entities_res12"] = snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        run_compute_local_nuisances_res12(self.config, run_dir, "compute_local_nuisances_res12", stage_dirs)
        stage_dirs["compute_local_nuisances_res12"] = nuis_dir = get_stage_run_dir(self.config, run_dir, "compute_local_nuisances_res12")

        feat_pq, bld3d_pq = (snap_dir / "super_magnet_features.parquet").as_posix(), (snap_dir / "building_3d_bosa_res12.parquet").as_posix()
        exp_brands = dict(self.db.execute(f"SELECT name_fr, has_explicit_brand FROM read_parquet('{feat_pq}') WHERE entity_role = 'POI'").fetchall())
        assert exp_brands["Action Uccle"] is True and exp_brands["La Casa Pasta"] is False
        bld_cats = {str(r[0]): (str(r[1]), str(r[2]), str(r[3])) for r in self.db.execute(f"SELECT entity_id, primary_cat, secondary_cat, tuple_slug FROM read_parquet('{bld3d_pq}')").fetchall()}
        assert bld_cats["bld_rehab"] == ("medical", "physical_medicine_and_rehabilitation", "bld_medical__physical_medicine_and_rehabilitation") and bld_cats["bld_med_raw"] == ("medical", "unclassified", "bld_medical__unclassified")

        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        daas_dir.mkdir(parents=True, exist_ok=True)
        proc_21 = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc_21.process_daas_index_res12(f"read_parquet('{(rm_dir / 'road_magnets_res12.parquet').as_posix()}')", f"read_parquet('{(snap_dir / 'magnet_bosa_stats_res12.parquet').as_posix()}')", f"read_parquet('{feat_pq}')", f"read_parquet('{bld3d_pq}')", f"read_parquet('{(nuis_dir / 'magnet_nuisances_res12.parquet').as_posix()}')", "flt_road_02", "flt_bld_02", {"places_place": "flt_poi_02", "base_land_use": "flt_lu_02"}, "out_super_magnet_idx_02", reports_out_dir=daas_dir)
        brand_tiers = {str(r[0]): (str(r[1]), float(r[2]), float(r[3]), bool(r[4])) for r in self.db.execute("SELECT brand_label, affluence_tier, brand_score, gravity_weight, is_chain FROM tmp_poi_brands_classified").fetchall()}
        for false_pos in ("Animo Studios", "Médi Vanderkindere", "Proxiparking", "La Casa Pasta", "Gamma GT", "Großcos", "Bœing"):
            assert brand_tiers[false_pos] == ("neutral", 50.0, 1.0, False)
        assert brand_tiers["Action"] == ("discount", 20.0, 1.4, True) and brand_tiers["Domino's Pizza"] == ("discount", 20.0, 1.0, True) and brand_tiers["GAMMA Anderlecht"] == ("discount", 20.0, 1.4, True)
        assert brand_tiers["Ladbrokes.be"] == ("discount", 20.0, 0.2, True) and brand_tiers["ING Longchamp"] == ("premium", 85.0, 1.7, True) and brand_tiers["Färm Uccle"] == ("premium", 85.0, 1.7, True)
        assert proc_21.get_daas_variables_cfg()["affluence_brand_score"]["aggregation_scope"] == "H3_RES10_RING3"
        assert self.db.execute("SELECT MAX(cobblestone_ratio), MIN(dist_rail_track_m) < 200.0, MAX(true_canopy_ratio) < 0.06 FROM out_super_magnet_idx_02").fetchone() == (0.0, True, True)
        assert self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{feat_pq}') WHERE entity_id = 'lu_res_big'").fetchone() == (0,)
        assert self.db.execute(f"SELECT primary_cat, secondary_cat FROM read_parquet('{feat_pq}') WHERE entity_id = 'stop_no_op'").fetchone() == ("UNKNOWN", "stop_bus")

        snap_csv_ovr, nuis_csv_ovr = self.tmp_path / "facade_snapping_ovr.csv", self.tmp_path / "local_nuisances_ovr.csv"
        snap_csv_ovr.write_text(open("config/csv/facade_snapping_cfg.csv", encoding="utf-8").read().replace(",UNKNOWN,NONE,", ",SNCF,NONE,").replace(",NONE,addr_bosa,", ",NONE,addr_ban,"), encoding="utf-8")
        nuis_csv_ovr.write_text(open("config/csv/local_nuisances_cfg.csv", encoding="utf-8").read().replace(",NUISANCE_TRANSIT,railway,", ",NUISANCE_TRANSIT,NONE,"), encoding="utf-8")
        cfg_ovr, run_ovr = {**self.config, "snap_facade_entities_res12.facade_snapping_cfg_csv": snap_csv_ovr.as_posix(), "compute_local_nuisances_res12.local_nuisances_cfg_csv": nuis_csv_ovr.as_posix()}, self.tmp_path / "data" / "runs" / "ISO_SUPER_OVR"
        run_snap_facade_entities_res12(cfg_ovr, run_ovr, "snap_facade_entities_res12", stage_dirs)
        ovr_feat_pq = (get_stage_run_dir(cfg_ovr, run_ovr, "snap_facade_entities_res12") / "super_magnet_features.parquet").as_posix()
        assert self.db.execute(f"SELECT primary_cat, secondary_cat FROM read_parquet('{ovr_feat_pq}') WHERE entity_id = 'stop_no_op'").fetchone() == ("SNCF", "stop_bus")
        assert self.db.execute(f"SELECT BOOL_AND(tuple_slug = 'addr_ban') FROM read_parquet('{ovr_feat_pq}') WHERE entity_role = 'ADDRESS'").fetchone() == (True,)
        run_compute_local_nuisances_res12(cfg_ovr, run_ovr, "compute_local_nuisances_res12", stage_dirs)
        assert self.db.execute(f"SELECT MIN(dist_rail_track_m) FROM read_parquet('{(get_stage_run_dir(cfg_ovr, run_ovr, 'compute_local_nuisances_res12') / 'magnet_nuisances_res12.parquet').as_posix()}')").fetchone() == (2000.0,)

        # Mission 182 & 283: Overture profiles (poi_brand_chains wd:/bp:/nm:, building_3d_calibration), mph->km/h + *_link & division_id ASC, DE/LB 0D hygiene 26c
        ov_root = self.tmp_path / "ov_prof_182"
        self.given_parquet("ov_ch_182", ParquetContractValidator.get_poi_brand_chains_contract(), rows=[{"brand_key": "'wd:Q483551'", "key_source": "'wikidata'", "brand_wikidata": "'Q483551'", "occurrence_count": "12::BIGINT", "is_chain": "TRUE"}, {"brand_key": "'bp:brand only'", "key_source": "'brand_primary'", "norm_name": "'brand only'", "occurrence_count": "6::BIGINT", "is_chain": "TRUE"}, {"brand_key": "'nm:local chain'", "key_source": "'name_primary'", "norm_name": "'local chain'", "occurrence_count": "5::BIGINT", "is_chain": "TRUE"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/profiles/poi_brand_chains.parquet")
        self.given_parquet("ov_b3d_182", ParquetContractValidator.get_building_3d_calibration_contract(), rows=[{"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'residential'", "class": "'apartments'", "n_total_entities": "50::BIGINT", "med_floor_height_m": "2.99::DOUBLE"}, {"country_iso2": "'BE'", "region_scope": "'BE-BRU'", "subtype": "'commercial'", "class": "'retail'", "n_total_entities": "50::BIGINT", "med_floor_height_m": "4.73::DOUBLE"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/profiles/building_3d_calibration.parquet")
        self.given_parquet("ov_div_182", ParquetContractValidator.get_overture_division_bridge_contract(), rows=[{"h3_cell": f"{true_c9}::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_be'", "country_iso2": "'BE'", "region_scope": "'BE-BRU'"}, {"h3_cell": "201::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_zz_fr'", "country_iso2": "'FR'", "region_scope": "'FR-GES'"}, {"h3_cell": "201::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_de'", "country_iso2": "'DE'", "region_scope": "'DE-NW'"}, {"h3_cell": "202::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_fr'", "country_iso2": "'FR'", "region_scope": "'FR-GES'"}], filename="ov_prof_182/2026-10-21.0/ds_182/derived/divisions/division_h3_res9_bridge.parquet")
        poi_wd_c = {**ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=True, metric_crs="EPSG:3035"), "misc": "STRUCT(name VARCHAR, basic_category VARCHAR, category VARCHAR, brand VARCHAR, brand_wikidata VARCHAR)"}
        self.given_table("flt_poi_182", poi_wd_c, rows=[{"id": "'p_wd_only'", "entity_id": "'p_wd_only'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924030 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Solo Shop', 'basic_category': 'retail', 'category': 'gift_shop', 'brand': NULL, 'brand_wikidata': 'Q483551'}"}, {"id": "'p_nm_chain'", "entity_id": "'p_nm_chain'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924032 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Local Chain', 'basic_category': 'retail', 'category': 'gift_shop', 'brand': NULL, 'brand_wikidata': NULL}"}, {"id": "'p_bp_chain'", "entity_id": "'p_bp_chain'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924034 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Brand Only', 'basic_category': 'retail', 'category': 'gift_shop', 'brand': NULL, 'brand_wikidata': NULL}"}])
        b3d_c = ParquetContractValidator.get_building_3d_bosa_res12_contract(metric_crs="EPSG:3035")
        self.given_table("bld3d_182_apt", b3d_c, rows=[{"entity_id": "'b_apt'", "h3_res9": f"{true_c9}::BIGINT", "primary_cat": "'residential'", "raw_subtype": "'residential'", "raw_class": "'apartments'", "area_2d_m2": "100.0::DOUBLE", "raw_height_m": "10.0::DOUBLE", "raw_floors": "NULL::INTEGER", "est_floors": "3.0::DOUBLE", "bld_3d_conf": "0.9::DOUBLE"}])
        self.given_table("bld3d_182_ret", b3d_c, rows=[{"entity_id": "'b_ret'", "h3_res9": f"{true_c9}::BIGINT", "primary_cat": "'commercial'", "raw_subtype": "'commercial'", "raw_class": "'retail'", "area_2d_m2": "100.0::DOUBLE", "raw_height_m": "10.0::DOUBLE", "raw_floors": "NULL::INTEGER", "est_floors": "3.0::DOUBLE", "bld_3d_conf": "0.9::DOUBLE"}])
        self.given_table(
            "flt_road_182", road_contract,
            rows=[
                {"id": "'seg_mph'", "entity_id": "'seg_mph'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093000, 3924050 3093000)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'MPH Rd', 'subtype': 'road', 'class': 'primary', 'subclass': 'street', 'name_fr': 'MPH Rd', 'name_nl': 'MPH Rd', 'speed_limits': [{'max_speed': {'value': 30, 'unit': 'mph'}}], 'road_surface': [{'value': 'asphalt'}]}"},
                {"id": "'seg_de_liv'", "entity_id": "'seg_de_liv'", "h3_cell": "201::BIGINT", "h3_res9": "[201]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093010, 3924050 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Spielstr', 'subtype': 'road', 'class': 'living_street', 'subclass': 'street', 'name_fr': 'Spielstr', 'name_nl': 'Spielstr', 'speed_limits': NULL, 'road_surface': NULL}"},
                {"id": "'seg_de_mw_link'", "entity_id": "'seg_de_mw_link'", "h3_cell": "201::BIGINT", "h3_res9": "[201]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093015, 3924050 3093015)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'A1 Ramp', 'subtype': 'road', 'class': 'motorway', 'subclass': 'link', 'name_fr': 'A1 Ramp', 'name_nl': 'A1 Ramp', 'speed_limits': NULL, 'road_surface': NULL}"},
                {"id": "'seg_fr_ter'", "entity_id": "'seg_fr_ter'", "h3_cell": "202::BIGINT", "h3_res9": "[202]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093020, 3924050 3093020)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue Ter', 'subtype': 'road', 'class': 'tertiary', 'subclass': 'street', 'name_fr': 'Rue Ter', 'name_nl': 'Rue Ter', 'speed_limits': NULL, 'road_surface': NULL}"},
            ],
        )
        rm_csv_ovr = self.tmp_path / "road_magnets_ovr_283.csv"
        rm_csv_ovr.write_text(open("config/csv/road_magnets_cfg.csv", encoding="utf-8").read().replace("motorway_link,*,true,false,99,70,BE:70|FR:70|NL:70|LU:70|DE:80,0.0,", "motorway_link,*,true,true,1,70,BE:70|FR:70|NL:70|LU:70|DE:80,2.5,"), encoding="utf-8")
        cfg_182 = {**self.config, "build_road_magnets_res12.road_magnets_cfg_csv": rm_csv_ovr.as_posix(), "global.overture_base_dir": ov_root.as_posix(), "ingest_overture_transit.overture_release": "2026-10-21.0", "ingest_overture_transit.overture_source_dataset": "ds_182", "global.active_countries": ["*", "BE", "FR", "NL", "LU", "DE"]}
        RoadMagnetsRes12Processor(self.db, config=cfg_182).process_road_magnets_res12("flt_road_182", "ov_div_182", {}, "topo_182", "mags_182", "div_182", "hw_182")
        spds_18 = dict(self.db.execute("SELECT segment_id, MAX(max_speed_kmh) FROM topo_182 GROUP BY 1").fetchall())
        assert spds_18 == {"seg_mph": 48, "seg_de_liv": 10, "seg_de_mw_link": 80, "seg_fr_ter": 50}
        p21_182 = BuildDaasIndexRes12Processor(self.db, config=cfg_182)
        bosa_pq, nuis_pq = f"read_parquet('{(snap_dir / 'magnet_bosa_stats_res12.parquet').as_posix()}')", f"read_parquet('{(nuis_dir / 'magnet_nuisances_res12.parquet').as_posix()}')"
        p21_182.process_daas_index_res12(f"read_parquet('{(rm_dir / 'road_magnets_res12.parquet').as_posix()}')", bosa_pq, None, "bld3d_182_apt", nuis_pq, "flt_road_182", None, {"places_place": "flt_poi_182"}, "idx_182_apt")
        ch_map = dict(self.db.execute("SELECT entity_id, is_chain FROM tmp_poi_brands_classified").fetchall())
        assert ch_map == {"p_wd_only": True, "p_nm_chain": True, "p_bp_chain": True}
        r_apt = self.db.execute("SELECT MAX(floor_area_ratio_3d) FROM idx_182_apt").fetchone()
        assert r_apt is not None and self.db.execute("SELECT traffic_stress_index FROM tmp_daas_road_canopy_res9 WHERE h3_res9 = ?", [true_c9]).fetchone() == (3.5,)
        assert self.db.execute("SELECT traffic_stress_index FROM tmp_daas_road_canopy_res9 WHERE h3_res9 = 202").fetchone() == (2.8,)
        p21_182.process_daas_index_res12(f"read_parquet('{(rm_dir / 'road_magnets_res12.parquet').as_posix()}')", bosa_pq, None, "bld3d_182_ret", nuis_pq, "flt_road_182", None, {"places_place": "flt_poi_182"}, "idx_182_ret")
        r_ret = self.db.execute("SELECT MAX(floor_area_ratio_3d) FROM idx_182_ret").fetchone()
        assert r_ret is not None and float(r_apt[0]) > float(r_ret[0])

        mf_c = ParquetContractValidator.get_super_magnet_features_contract()
        c11_row = self.db.execute("SELECT h3_to_children_udf(?, 11)[1]::BIGINT", [true_c9]).fetchone()
        assert c11_row is not None
        r11_id = int(c11_row[0])
        self.given_table("mf_hyg_182", mf_c, rows=[
            {"entity_id": "'h_de_bad'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Zahnarzt Krankenhaus'", "name_nl": "NULL"},
            {"entity_id": "'h_lb_ok'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Spidol'", "name_nl": "NULL"},
            {"entity_id": "'t_de_ok'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "NULL", "name_nl": "'Rathaus Eupen'"},
            {"entity_id": "'t_de_aussen'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "h3_res11": f"{r11_id}::BIGINT", "h3_res9": f"{true_c9}::BIGINT", "name_fr": "'Außenstelle Rathaus'", "name_nl": "NULL"},
        ])
        PrepTargets0dPointProcessor(self.db, config=cfg_182).process_targets_0d_point("mf_hyg_182", None, None, "out_t0d_182")
        kept_0d = {str(r[0]) for r in self.db.execute("SELECT entity_id FROM out_t0d_182").fetchall()}
        assert kept_0d == {"h_lb_ok", "t_de_ok"}
