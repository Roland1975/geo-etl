# tests/reg/super_entity/test_REG_SUPER_02_poi_to_bld_and_3d_rules.py

from pathlib import Path

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegSuper02PoiToBldAnd3dRules(BaseGeoETLTest):
    """[REG-SUPER-02] Verifies CSV-driven POI->building mapping, BOSA 3D decoding/bounds, norm_lex_by_lang & country_iso2 routing."""

    def test_REG_SUPER_02_poi_to_bld_and_3d_rules(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        register_core_spatial_udfs(self.db)
        c_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 12)::BIGINT, h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 11)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
        ).fetchone()
        assert c_row is not None
        c9, c8, c12, c11 = int(c_row[0]), int(c_row[1]), int(c_row[2]), int(c_row[3])
        self.config["build_daas_index_res12.export_ascii_reports"] = False

        def to_wgs(wkt: str) -> str:
            return f"ST_Transform(ST_GeomFromText('{wkt}'), 'EPSG:3035', 'OGC:CRS84', true)"

        def poly(x0: float, y0: float) -> str:
            return to_wgs(f"POLYGON(({x0} {y0}, {x0} {y0 + 10}, {x0 + 10} {y0 + 10}, {x0 + 10} {y0}, {x0} {y0}))")

        self.given_table(
            "raw_rd",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"},
            rows=[{"id": "'s1'", "geometry": to_wgs("LINESTRING(3924000 3093015, 3924160 3093015)"), "names": "{'primary': 'Rue A - Straat A'}", "class": "'residential'", "subclass": "'street'"}],
        )
        self.given_table("raw_lu", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"}, [])
        self.given_table(
            "raw_bld",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "height": "DOUBLE", "num_floors": "INTEGER"},
            rows=[
                {"id": "'b_med'", "geometry": poly(3924000, 3093000), "names": "{'primary': ''}", "subtype": "''", "class": "''", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_rel'", "geometry": poly(3924015, 3093000), "names": "{'primary': ''}", "subtype": "''", "class": "''", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_def'", "geometry": poly(3924030, 3093000), "names": "{'primary': ''}", "subtype": "''", "class": "''", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_box'", "geometry": poly(3924045, 3093000), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'house'", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_hun'", "geometry": poly(3924060, 3093000), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'apartments'", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_pfx'", "geometry": poly(3924075, 3093000), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'apartments'", "height": "NULL", "num_floors": "NULL"},
                {"id": "'b_zfl'", "geometry": poly(3924000, 3093025), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'house'", "height": "NULL", "num_floors": "0"},
                {"id": "'b_lowh'", "geometry": poly(3924015, 3093025), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'house'", "height": "0.4", "num_floors": "NULL"},
            ],
        )
        self.given_table(
            "raw_poi",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "operating_status": "VARCHAR", "confidence": "DOUBLE"},
            rows=[
                {"id": "'p_med'", "geometry": to_wgs("POINT(3924005 3093005)"), "names": "{'primary': 'H'}", "basic_category": "'hospital'", "taxonomy": "{'primary': 'hospital'}", "operating_status": "'open'", "confidence": "0.95"},
                {"id": "'p_rel'", "geometry": to_wgs("POINT(3924020 3093005)"), "names": "{'primary': 'C'}", "basic_category": "'christian_place_of_worship'", "taxonomy": "{'primary': 'christian_place_of_worship'}", "operating_status": "'open'", "confidence": "0.95"},
                {"id": "'p_def'", "geometry": to_wgs("POINT(3924035 3093005)"), "names": "{'primary': 'B'}", "basic_category": "'food_and_beverage_store'", "taxonomy": "{'primary': 'bakery'}", "operating_status": "'open'", "confidence": "0.95"},
            ],
        )
        self.given_table(
            "raw_addr",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR"},
            rows=[
                {"id": "'a_box'", "geometry": to_wgs("POINT(3924050 3093005)"), "street": "'Rue A'", "number": "'10'", "unit": "'BTE 12'", "postcode": "'1000'", "country": "'BE'"},
                {"id": "'a_h1'", "geometry": to_wgs("POINT(3924065 3093005)"), "street": "'Rue A'", "number": "'12'", "unit": "'A.302'", "postcode": "'1000'", "country": "'BE'"},
                {"id": "'a_h2'", "geometry": to_wgs("POINT(3924065 3093006)"), "street": "'Rue A'", "number": "'12'", "unit": "'A.304'", "postcode": "'1000'", "country": "'BE'"},
                {"id": "'a_px'", "geometry": to_wgs("POINT(3924080 3093005)"), "street": "'Rue A'", "number": "'14'", "unit": "'RC+4'", "postcode": "'1000'", "country": "'BE'"},
            ],
        )
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [{"h3_cell": f"{c9}::BIGINT", "parent_h3_cell": f"{c8}::BIGINT", "hierarchy_level": "4", "division_id": "'d_be'", "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'"}])

        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        proc50 = OvertureMorphologyStoreProcessor(self.db, config=self.config)
        proc50.process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bld", "addresses_address": "raw_addr", "places_place": "raw_poi"}, "raw_div", {}, None, out_t)
        res50 = {r[0]: (r[1], float(r[2]), float(r[3])) for r in self.db.execute("SELECT entity_id, primary_cat, est_floors, bld_3d_conf FROM ov_b3d").fetchall()}
        assert res50["b_med"] == ("medical", 3.0, 0.35) and res50["b_rel"] == ("religious", 2.0, 0.35) and res50["b_def"] == ("commercial", 3.0, 0.35)
        assert res50["b_box"] == ("residential", 2.0, 0.35) and res50["b_hun"] == ("residential", 4.0, 0.95) and res50["b_pfx"] == ("residential", 5.0, 0.95)
        assert res50["b_zfl"] == ("residential", 2.0, 0.35) and res50["b_lowh"] == ("residential", 1.0, 1.0)

        # CSV override sensitivity in Stage 50 + Stage 21 mixed ground floor offset
        ov_poi, ov_b3d = self.tmp_path / "ov_poi_to_bld.csv", self.tmp_path / "ov_b3d_rules.csv"
        ov_poi.write_text(Path("config/csv/poi_to_building_cat_cfg.csv").read_text(encoding="utf-8").replace(",DEFAULT,commercial,999,", ",DEFAULT,industrial,999,"), encoding="utf-8")
        ov_b3d.write_text(Path("config/csv/building_3d_rules_cfg.csv").read_text(encoding="utf-8").replace(",default_floors_residential,DEFAULT,2.0,0.0,", ",default_floors_residential,DEFAULT,4.0,0.0,").replace(",conf_fallback,NONE,0.35,0.0,", ",conf_fallback,NONE,0.55,0.0,"), encoding="utf-8")
        cfg_ov = {**self.config, "overture_build_morphology_store.poi_to_building_cat_cfg_csv": ov_poi.as_posix(), "overture_build_morphology_store.building_3d_rules_cfg_csv": ov_b3d.as_posix()}
        OvertureMorphologyStoreProcessor(self.db, config=cfg_ov).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bld", "addresses_address": "raw_addr", "places_place": "raw_poi"}, "raw_div", {}, None, out_t)
        res50_ov = {r[0]: (r[1], float(r[2]), float(r[3])) for r in self.db.execute("SELECT entity_id, primary_cat, est_floors, bld_3d_conf FROM ov_b3d").fetchall()}
        assert res50_ov["b_def"] == ("industrial", 4.0, 0.55) and res50_ov["b_box"] == ("residential", 4.0, 0.55)

        self.given_table("t_mixed_b3d", ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_building_3d_bosa_res12"), rows=[{"entity_id": "'b_mix'", "primary_cat": "'commercial'", "secondary_cat": "'shop'", "tuple_slug": "'bld_commercial__shop'", "is_residential_locked": "FALSE", "n_units": "1", "area_2d_m2": "100.0", "est_floors": "4.0", "bld_3d_conf": "0.95", "h3_res12": str(c12), "h3_res11": str(c11), "h3_res9": str(c9), "geometry": "ST_Multi(ST_GeomFromText('POINT(3924035 3093015)'))::GEOMETRY('EPSG:3035')"}])
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12("ov_mag", None, None, "t_mixed_b3d", None, None, None, {}, "o_idx_m1")
        ov_mix = self.tmp_path / "ov_b3d_mix.csv"
        ov_mix.write_text(Path("config/csv/building_3d_rules_cfg.csv").read_text(encoding="utf-8").replace(",mixed_ground_floor_offset,NONE,1.0,1.0,", ",mixed_ground_floor_offset,NONE,2.0,1.0,"), encoding="utf-8")
        for v in ("tmp_magnet_bosa_stats", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v}")
        BuildDaasIndexRes12Processor(self.db, config={**self.config, "build_daas_index_res12.building_3d_rules_cfg_csv": ov_mix.as_posix()}).process_daas_index_res12("ov_mag", None, None, "t_mixed_b3d", None, None, None, {}, "o_idx_m2")
        p1, p2 = self.db.execute("SELECT residential_purity_3d FROM o_idx_m1").fetchone(), self.db.execute("SELECT residential_purity_3d FROM o_idx_m2").fetchone()
        assert p1 is not None and p2 is not None and abs(float(p1[0]) - 0.75) < 1e-4 and abs(float(p2[0]) - 0.50) < 1e-4

        # Multi-country SSOT CSVs + CASE country_iso2 unit routing + has_unit_3d_signal profile guard
        assert len(proc50.load_cfg_csv_to_temp_table("prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_hyg_be")) == 6
        assert len(proc50.load_cfg_csv_to_temp_table("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_br_be")) == 162
        cfg_all = {**self.config, "global.active_countries": ["*", "BE", "FR", "NL", "LU", "DE"]}
        all_br = OvertureMorphologyStoreProcessor(self.db, config=cfg_all).load_cfg_csv_to_temp_table("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_br_all")
        assert len(all_br) == 225 and all(b in all_br for b in ("e.leclerc", "monoprix", "boulanger", "albert heijn", "jumbo", "etos", "cactus", "pall center", "fischer", "rewe", "edeka", "dm", "rossmann"))

        mc_specs = [
            ("b_fr_etg", "FR", 3924000, [("ETG 3", 1)], (4.0, 0.95, 1, 1)),
            ("b_fr_rdc", "FR", 3924012, [("RDC+2", 2)], (3.0, 0.95, 1, 1)),
            ("b_fr_app", "FR", 3924024, [("APP 302", 3), ("APP 304", 3)], (4.0, 0.95, 2, 2)),
            ("b_nl_hg", "NL", 3924036, [("2 HOOG", 4)], (3.0, 0.95, 1, 1)),
            ("b_nl_hs", "NL", 3924048, [("HS+3", 5)], (4.0, 0.95, 1, 1)),
            ("b_lu_et", "LU", 3924060, [("ET 4", 6)], (5.0, 0.95, 1, 1)),
            ("b_de_og", "DE", 3924072, [("3. OG", 7)], (4.0, 0.95, 1, 1)),
            ("b_de_eg", "DE", 3924084, [("EG+2", 8)], (3.0, 0.95, 1, 1)),
            ("b_be_3a", "BE", 3924096, [("3A", 9)], (4.0, 0.95, 1, 1)),
            ("b_nl_3a", "NL", 3924108, [("3A", 10)], (2.0, 0.35, 1, 1)),
            ("b_be_bte", "BE", 3924144, [("BTE 1", 13), ("BTE 2", 13)], (2.0, 0.80, 2, 2)),
        ]
        self.given_table("raw_bld_mc", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"}, rows=[{"id": f"'{bid}'", "geometry": poly(x0, 3093000), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'apartments'"} for bid, _, x0, _, _ in mc_specs])
        self.given_table("raw_addr_mc", {"id": "VARCHAR", "geometry": "GEOMETRY", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR"}, rows=[{"id": f"'a_{bid}_{i}'", "geometry": to_wgs(f"POINT({x0 + 5} {3093005 + i})"), "street": "'Rue A'", "number": f"'{hn}'", "unit": f"'{u}'", "postcode": "'1000'", "country": f"'{c}'"} for bid, c, x0, units, _ in mc_specs for i, (u, hn) in enumerate(units)])
        OvertureMorphologyStoreProcessor(self.db, config=cfg_all).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bld_mc", "addresses_address": "raw_addr_mc", "places_place": "raw_poi"}, "raw_div", {}, None, out_t)
        res_mc = {r[0]: (float(r[1]), float(r[2]), int(r[3]), int(r[4])) for r in self.db.execute("SELECT entity_id, est_floors, bld_3d_conf, n_addrs, n_units FROM ov_b3d").fetchall()}
        for bid, _, _, _, exp in mc_specs:
            assert res_mc[bid] == exp, f"{bid}: got {res_mc[bid]} != {exp}"

        self.given_table("mock_ov_prof", {"country_iso2": "VARCHAR", "has_unit_3d_signal": "BOOLEAN"}, [{"country_iso2": "'FR'", "has_unit_3d_signal": "FALSE"}, {"country_iso2": "'BE'", "has_unit_3d_signal": "TRUE"}])
        OvertureMorphologyStoreProcessor(self.db, config=cfg_all).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bld_mc", "addresses_address": "raw_addr_mc", "places_place": "raw_poi"}, "raw_div", {}, "mock_ov_prof", out_t)
        assert self.db.execute("SELECT est_floors, bld_3d_conf FROM ov_b3d WHERE entity_id = 'b_fr_etg'").fetchone() == (2.0, 0.35)
        assert self.db.execute("SELECT est_floors, bld_3d_conf FROM ov_b3d WHERE entity_id = 'b_be_3a'").fetchone() == (4.0, 0.95)

        lex_meta = proc50.register_street_lexical_macro(self.db, cfg_all, "overture_build_morphology_store")
        for raw_pc, exp_pc in (("NL-6211 AB", "6211 AB"), ("6211 AB", "6211 AB"), ("L-1234", "1234")):
            assert self.db.execute("SELECT regexp_replace(?, ?, '')", [raw_pc, lex_meta["postcode_clean_re"]]).fetchone() == (exp_pc,)
        assert self.db.execute("SELECT norm_lex('Hauptstraße'), norm_lex('GROßSTRASSE')").fetchone() == ("haupt", "gross")
        assert self.db.execute("SELECT norm_lex_by_lang('Allée des Champs', 'FR'), norm_lex_by_lang('All Park', 'NL'), norm_lex_by_lang('Am Rathaus', 'DE'), norm_lex_by_lang('Rue Am', 'FR'), norm_lex_by_lang('Ch de Waterloo', 'FR'), norm_lex_by_lang('Ch Street', 'DE')").fetchone() == ("champs", "all", "rathaus", "am", "waterloo", "ch street")
        assert self.db.execute("SELECT split_bilingual_by_lang('Rue A - Straat A', 'FR_NL', 1), split_bilingual_by_lang('Rue A - Straat A', 'FR_NL', 2), split_bilingual_by_lang('Rue Jean - Jacques', 'FR', 1)").fetchone() == ("Rue A", "Straat A", "Rue Jean - Jacques")
