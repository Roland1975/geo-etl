# tests/reg/super_entity/test_REG_SUPER_02_brands_and_road_cfg.py

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_road_magnets_res12 import (
    run as run_build_road_magnets_res12,
)
from executors.exec_compute_local_nuisances_res12 import (
    run as run_compute_local_nuisances_res12,
)
from executors.exec_snap_facade_entities_res12 import (
    run as run_snap_facade_entities_res12,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper02BrandsAndRoadCfg(SuperEntitySuiteMixin, BaseGeoETLTest):
    """
    [REG-SUPER-02] Validates:
    1) UTF-8 word-boundary regex, homonym guard, and requires_brand_or_exact / has_explicit_brand in Stage 21
       (Animo Studios, Médi Vanderkindere, Proxiparking, La Casa Pasta -> neutral 50.0 vs Action Uccle -> value 30.0
       and ING Longchamp, Färm Uccle -> premium 85.0).
    2) Stage 19 poi_imp reclassification on Lot 9A medical categories and secondary_cat normalization (0 duplicate subtype).
    3) Driving 01_morpho_and_road_canopy.sql via road_magnets_cfg.csv and base_land_use railway polygon boundaries in Stage 20.
    """

    def test_REG_SUPER_02_utf8_brand_boundaries_road_cfg_and_railway_poly(self) -> None:
        register_core_spatial_udfs(self.db)
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()
        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        clip_dir = get_stage_run_dir(self.config, run_dir, "build_entity_clipped_store")
        for d in (ent_dir, clip_dir):
            d.mkdir(parents=True, exist_ok=True)

        c9_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
        ).fetchone()
        assert c9_row is not None
        true_c9 = int(c9_row[0])

        self.given_master_table(
            "flt_poi_02",
            rows=[
                {"id": "'p_animo'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924015 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Animo Studios', 'basic_category': 'retail', 'category': 'gift_shop', 'name_fr': 'Animo Studios', 'name_nl': 'Animo Studios', 'brand': '', 'street': 'Rue A', 'number': '1', 'postcode': '1180'}"},
                {"id": "'p_medi'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924018 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Médi Vanderkindere', 'basic_category': 'health_care', 'category': 'doctors_office', 'name_fr': 'Médi Vanderkindere', 'name_nl': 'Médi Vanderkindere', 'brand': '', 'street': 'Rue A', 'number': '2', 'postcode': '1180'}"},
                {"id": "'p_proxi'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924022 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Proxiparking', 'basic_category': 'parking', 'category': 'parking', 'name_fr': 'Proxiparking', 'name_nl': 'Proxiparking', 'brand': '', 'street': 'Rue A', 'number': '3', 'postcode': '1180'}"},
                {"id": "'p_casa'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924026 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'La Casa Pasta', 'basic_category': 'restaurant', 'category': 'italian_restaurant', 'name_fr': 'La Casa Pasta', 'name_nl': 'La Casa Pasta', 'brand': '', 'street': 'Rue A', 'number': '4', 'postcode': '1180'}"},
                {"id": "'p_ing'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924030 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'ING Longchamp', 'basic_category': 'financial_service', 'category': 'bank_credit_union', 'name_fr': 'ING Longchamp', 'name_nl': 'ING Longchamp', 'brand': '', 'street': 'Rue A', 'number': '5', 'postcode': '1180'}"},
                {"id": "'p_farm'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924034 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Färm Uccle', 'basic_category': 'food_and_beverage_store', 'category': 'supermarket', 'name_fr': 'Färm Uccle', 'name_nl': 'Färm Ukkel', 'brand': '', 'street': 'Rue A', 'number': '6', 'postcode': '1180'}"},
                {"id": "'p_action'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924038 3093008)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Action Uccle', 'basic_category': 'retail', 'category': 'discount_store', 'name_fr': 'Action Uccle', 'name_nl': 'Action Ukkel', 'brand': 'Action', 'street': 'Rue A', 'number': '7', 'postcode': '1180'}"},
                {"id": "'p_rehab'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924045 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Centre Rehab Uccle', 'basic_category': 'physical_medicine_and_rehabilitation', 'category': 'physical_medicine_and_rehabilitation', 'name_fr': 'Centre Rehab Uccle', 'name_nl': 'Rehab Ukkel', 'brand': '', 'street': 'Rue A', 'number': '8', 'postcode': '1180'}"},
                {"id": "'p_dominos'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924020 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Domino''s Pizza', 'basic_category': 'restaurant', 'category': 'pizza_restaurant', 'name_fr': 'Domino''s Pizza', 'name_nl': 'Domino''s Pizza', 'brand': '', 'street': 'Rue A', 'number': '9', 'postcode': '1180'}"},
                {"id": "'p_gamma_ok'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924024 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'GAMMA Anderlecht', 'basic_category': 'hardware_home_and_garden_store', 'category': 'hardware_store', 'name_fr': 'GAMMA Anderlecht', 'name_nl': 'GAMMA Anderlecht', 'brand': '', 'street': 'Rue A', 'number': '10', 'postcode': '1180'}"},
                {"id": "'p_gamma_gt'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924028 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Gamma GT', 'basic_category': 'restaurant', 'category': 'restaurant', 'name_fr': 'Gamma GT', 'name_nl': 'Gamma GT', 'brand': '', 'street': 'Rue A', 'number': '11', 'postcode': '1180'}"},
                {"id": "'p_ladbrokes'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924032 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Ladbrokes.be', 'basic_category': 'bar', 'category': 'bar', 'name_fr': 'Ladbrokes.be', 'name_nl': 'Ladbrokes.be', 'brand': 'Ladbrokes.be', 'street': 'Rue A', 'number': '12', 'postcode': '1180'}"},
            ],
            resolutions=[8, 9],
            include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_bld_02",
            rows=[
                {"id": "'bld_comm_1'", "entity_id": "'bld_comm'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093020, 3924020 3093020, 3924020 3093000, 3924000 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': '', 'class': ''}"},
                {"id": "'bld_rehab_1'", "entity_id": "'bld_rehab'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924040 3093000, 3924040 3093015, 3924055 3093015, 3924055 3093000, 3924040 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': 'unclassified', 'class': ''}"},
                {"id": "'bld_med_raw_1'", "entity_id": "'bld_med_raw'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924056 3093000, 3924056 3093015, 3924065 3093015, 3924065 3093000, 3924056 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Clinique Raw', 'subtype': 'medical', 'class': ''}"},
            ],
            resolutions=[8, 9],
            include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_lu_02",
            rows=[
                {"id": "'lu_park'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093030, 3924080 3093030, 3924080 3093090, 3924000 3093090, 3924000 3093030))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Parc Brugmann', 'subtype': 'park', 'class': 'park', 'name_fr': 'Parc Brugmann', 'name_nl': 'Brugmannpark'}"},
                {"id": "'lu_rail_corridor'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924100 3093000, 3924120 3093000, 3924120 3093050, 3924100 3093050, 3924100 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Ligne 124 SNCB', 'subtype': 'transportation', 'class': 'railway', 'name_fr': 'Ligne 124 SNCB', 'name_nl': 'Spoorlijn 124'}"},
                {"id": "'lu_res_big'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924200 3093000, 3924300 3093000, 3924300 3093100, 3924200 3093100, 3924200 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': '', 'subtype': 'residential', 'class': 'residential', 'name_fr': '', 'name_nl': ''}"},
            ],
            resolutions=[8, 9],
            include_siblings=True, metric_crs="EPSG:3035",
        )
        road_contract = dict(ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=True, metric_crs="EPSG:3035"))
        road_contract["misc"] = (
            "STRUCT(name VARCHAR, subtype VARCHAR, class VARCHAR, subclass VARCHAR, name_fr VARCHAR, name_nl VARCHAR, "
            "speed_limits STRUCT(max_speed STRUCT(value INTEGER, unit VARCHAR))[], road_surface STRUCT(value VARCHAR)[])"
        )
        self.given_table(
            "flt_road_02",
            road_contract,
            rows=[
                {"id": "'seg_res_asphalt'", "entity_id": "'seg_res_asphalt'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093000, 3924065 3093000)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue A', 'subtype': 'road', 'class': 'residential', 'subclass': 'street', 'name_fr': 'Rue A', 'name_nl': 'Straat A', 'speed_limits': [{'max_speed': {'value': 30, 'unit': 'km/h'}}], 'road_surface': [{'value': 'asphalt'}]}"},
                {"id": "'seg_footway_paved'", "entity_id": "'seg_footway_paved'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093002, 3924065 3093002)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': '', 'subtype': 'road', 'class': 'footway', 'subclass': 'footway', 'name_fr': '', 'name_nl': '', 'speed_limits': [{'max_speed': {'value': 5, 'unit': 'km/h'}}], 'road_surface': [{'value': 'paving_stones'}]}"},
            ],
        )

        for tbl, fname in (
            ("flt_bld_02", "buildings_building.parquet"),
            ("flt_lu_02", "base_land_use.parquet"),
            ("flt_addr", "addresses_address.parquet"),
            ("flt_poi_02", "places_place.parquet"),
            ("flt_road_02", "transportation_segment.parquet"),
            ("flt_route", "transit_route.parquet"),
        ):
            self.db.execute(f"UPDATE {tbl} SET h3_cell = {true_c9}::BIGINT, h3_res9 = [{true_c9}]::BIGINT[]")
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")
        stop_contract = dict(ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=True, metric_crs="EPSG:3035"))
        stop_contract["misc"] = "STRUCT(name VARCHAR, operator VARCHAR, route_type VARCHAR)"
        self.given_table(
            "flt_stop_02",
            stop_contract,
            rows=[{"id": "'stop_no_op'", "entity_id": "'stop_no_op'", "h3_cell": f"{true_c9}::BIGINT", "h3_res9": f"[{true_c9}]::BIGINT[]", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924030 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'transit'", "type": "'stop'", "misc": "{'name': 'Gare Test', 'operator': NULL, 'route_type': NULL}"}],
        )
        self.db.execute(f"COPY flt_stop_02 TO '{(stage_dirs['filter_entity_store'] / 'transit_stop.parquet').as_posix()}' (FORMAT PARQUET)")

        self.db.execute(f"UPDATE div_bridge SET h3_cell = {true_c9}::BIGINT")
        self.db.execute(f"COPY div_bridge TO '{(stage_dirs['build_division_store'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_bld_02 TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY flt_road_02 TO '{(clip_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")
        stage_dirs["build_entity_store"] = ent_dir
        stage_dirs["build_entity_clipped_store"] = clip_dir

        run_build_road_magnets_res12(self.config, run_dir, "build_road_magnets_res12", stage_dirs)
        rm_dir = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")
        stage_dirs["build_road_magnets_res12"] = rm_dir
        run_snap_facade_entities_res12(self.config, run_dir, "snap_facade_entities_res12", stage_dirs)
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        stage_dirs["snap_facade_entities_res12"] = snap_dir
        run_compute_local_nuisances_res12(self.config, run_dir, "compute_local_nuisances_res12", stage_dirs)
        nuis_dir = get_stage_run_dir(self.config, run_dir, "compute_local_nuisances_res12")
        stage_dirs["compute_local_nuisances_res12"] = nuis_dir

        feat_pq = (snap_dir / "super_magnet_features.parquet").as_posix()
        bld3d_pq = (snap_dir / "building_3d_bosa_res12.parquet").as_posix()
        exp_brands = dict(self.db.execute(f"SELECT name_fr, has_explicit_brand FROM read_parquet('{feat_pq}') WHERE entity_role = 'POI'").fetchall())
        assert exp_brands["Action Uccle"] is True and exp_brands["La Casa Pasta"] is False
        bld_cats = {
            str(r[0]): (str(r[1]), str(r[2]), str(r[3]))
            for r in self.db.execute(f"SELECT entity_id, primary_cat, secondary_cat, tuple_slug FROM read_parquet('{bld3d_pq}')").fetchall()
        }
        assert bld_cats["bld_rehab"] == ("medical", "physical_medicine_and_rehabilitation", "bld_medical__physical_medicine_and_rehabilitation")
        assert bld_cats["bld_med_raw"] == ("medical", "unclassified", "bld_medical__unclassified")

        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        daas_dir.mkdir(parents=True, exist_ok=True)
        proc_21 = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc_21.process_daas_index_res12(
            f"read_parquet('{(rm_dir / 'road_magnets_res12.parquet').as_posix()}')",
            f"read_parquet('{(snap_dir / 'magnet_bosa_stats_res12.parquet').as_posix()}')",
            f"read_parquet('{feat_pq}')",
            f"read_parquet('{bld3d_pq}')",
            f"read_parquet('{(nuis_dir / 'magnet_nuisances_res12.parquet').as_posix()}')",
            "flt_road_02",
            "flt_bld_02",
            {"places_place": "flt_poi_02", "base_land_use": "flt_lu_02"},
            "out_super_magnet_idx_02",
            reports_out_dir=daas_dir,
        )

        brand_tiers = {
            str(r[0]): (str(r[1]), float(r[2]), float(r[3]), bool(r[4]))
            for r in self.db.execute(
                "SELECT brand_label, affluence_tier, brand_score, gravity_weight, is_chain FROM tmp_poi_brands_classified"
            ).fetchall()
        }
        for false_pos in ("Animo Studios", "Médi Vanderkindere", "Proxiparking", "La Casa Pasta", "Gamma GT"):
            assert brand_tiers[false_pos] == ("neutral", 50.0, 1.0, False)
        assert brand_tiers["Action"] == ("discount", 20.0, 1.4, True)
        assert brand_tiers["Domino's Pizza"] == ("discount", 20.0, 1.0, True)
        assert brand_tiers["GAMMA Anderlecht"] == ("discount", 20.0, 1.4, True)
        assert brand_tiers["Ladbrokes.be"] == ("discount", 20.0, 0.2, True)
        assert brand_tiers["ING Longchamp"] == ("premium", 85.0, 1.7, True)
        assert brand_tiers["Färm Uccle"] == ("premium", 85.0, 1.7, True)
        assert proc_21.get_daas_variables_cfg()["affluence_brand_score"]["aggregation_scope"] == "H3_RES10_RING3"

        row_daas = self.db.execute(
            "SELECT MAX(cobblestone_ratio), MIN(dist_rail_track_m) < 200.0, MAX(true_canopy_ratio) < 0.06 FROM out_super_magnet_idx_02"
        ).fetchone()
        assert row_daas == (0.0, True, True)

        lu_excl = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{feat_pq}') WHERE entity_id = 'lu_res_big'").fetchone()
        assert lu_excl == (0,)
        stop_def = self.db.execute(f"SELECT primary_cat, secondary_cat FROM read_parquet('{feat_pq}') WHERE entity_id = 'stop_no_op'").fetchone()
        assert stop_def == ("UNKNOWN", "stop_bus")
        snap_csv_ovr = self.tmp_path / "facade_snapping_ovr.csv"
        snap_csv_ovr.write_text(
            open("config/csv/facade_snapping_cfg.csv", encoding="utf-8").read().replace(",UNKNOWN,NONE,", ",SNCF,NONE,").replace(",NONE,addr_bosa,", ",NONE,addr_ban,"),
            encoding="utf-8",
        )
        nuis_csv_ovr = self.tmp_path / "local_nuisances_ovr.csv"
        nuis_csv_ovr.write_text(
            open("config/csv/local_nuisances_cfg.csv", encoding="utf-8").read().replace(",NUISANCE_TRANSIT,railway,", ",NUISANCE_TRANSIT,NONE,"),
            encoding="utf-8",
        )
        cfg_ovr = dict(self.config)
        cfg_ovr["snap_facade_entities_res12.facade_snapping_cfg_csv"] = snap_csv_ovr.as_posix()
        cfg_ovr["compute_local_nuisances_res12.local_nuisances_cfg_csv"] = nuis_csv_ovr.as_posix()
        run_ovr = self.tmp_path / "data" / "runs" / "ISO_SUPER_OVR"
        run_snap_facade_entities_res12(cfg_ovr, run_ovr, "snap_facade_entities_res12", stage_dirs)
        ovr_feat_pq = (get_stage_run_dir(cfg_ovr, run_ovr, "snap_facade_entities_res12") / "super_magnet_features.parquet").as_posix()
        assert self.db.execute(f"SELECT primary_cat, secondary_cat FROM read_parquet('{ovr_feat_pq}') WHERE entity_id = 'stop_no_op'").fetchone() == ("SNCF", "stop_bus")
        assert self.db.execute(f"SELECT BOOL_AND(tuple_slug = 'addr_ban') FROM read_parquet('{ovr_feat_pq}') WHERE entity_role = 'ADDRESS'").fetchone() == (True,)
        run_compute_local_nuisances_res12(cfg_ovr, run_ovr, "compute_local_nuisances_res12", stage_dirs)
        ovr_nuis_pq = (get_stage_run_dir(cfg_ovr, run_ovr, "compute_local_nuisances_res12") / "magnet_nuisances_res12.parquet").as_posix()
        assert self.db.execute(f"SELECT MIN(dist_rail_track_m) FROM read_parquet('{ovr_nuis_pq}')").fetchone() == (2000.0,)
