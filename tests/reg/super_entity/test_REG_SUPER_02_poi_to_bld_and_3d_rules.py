# tests/reg/super_entity/test_REG_SUPER_02_poi_to_bld_and_3d_rules.py

from pathlib import Path

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_snap_facade_entities_res12 import SnapFacadeEntitiesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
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
        h3_b = {"h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c9}]::BIGINT[]"}
        run_dir = self.tmp_path / "data" / "runs" / "ISO_P2B_TEST"
        s19_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        s19_dir.mkdir(parents=True, exist_ok=True)
        self.config["snap_facade_entities_res12.export_ascii_reports"] = False
        self.config["build_daas_index_res12.export_ascii_reports"] = False

        def poly(x0: float, y0: float) -> str:
            return f"ST_Multi(ST_GeomFromText('POLYGON(({x0} {y0}, {x0} {y0+10}, {x0+10} {y0+10}, {x0+10} {y0}, {x0} {y0}))'))::GEOMETRY('EPSG:3035')"

        self.given_master_table("t_bld", rows=[
            {"id": "'b_med'", "entity_id": "'b_med'", "has_name": "FALSE", "geometry": poly(3924000, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': '', 'class': '', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_rel'", "entity_id": "'b_rel'", "has_name": "FALSE", "geometry": poly(3924015, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': '', 'class': '', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_def'", "entity_id": "'b_def'", "has_name": "FALSE", "geometry": poly(3924030, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': '', 'class': '', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_box'", "entity_id": "'b_box'", "has_name": "FALSE", "geometry": poly(3924045, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'house', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_hun'", "entity_id": "'b_hun'", "has_name": "FALSE", "geometry": poly(3924060, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'apartments', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_pfx'", "entity_id": "'b_pfx'", "has_name": "FALSE", "geometry": poly(3924075, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'apartments', 'height': '', 'num_floors': ''}", **h3_b},
            {"id": "'b_zfl'", "entity_id": "'b_zfl'", "has_name": "FALSE", "geometry": poly(3924000, 3093025), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'house', 'height': '', 'num_floors': '0'}", **h3_b},
            {"id": "'b_lowh'", "entity_id": "'b_lowh'", "has_name": "FALSE", "geometry": poly(3924015, 3093025), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'house', 'height': '0.4', 'num_floors': ''}", **h3_b},
            {"id": "'b_unsnap'", "entity_id": "'b_unsnap'", "has_name": "FALSE", "geometry": poly(3924500, 3093500), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'house', 'height': '', 'num_floors': ''}", **h3_b},
        ], resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")
        self.given_master_table("t_poi", rows=[
            {"id": "'p_med'", "entity_id": "'p_med'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924005 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'H', 'basic_category': 'hospital', 'category': 'hospital', 'street': 'Rue A 1', 'postcode': '1000'}", **h3_b},
            {"id": "'p_rel'", "entity_id": "'p_rel'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924020 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'C', 'basic_category': 'christian_place_of_worship', 'category': 'christian_place_of_worship', 'street': 'Rue A 2', 'postcode': '1000'}", **h3_b},
            {"id": "'p_def'", "entity_id": "'p_def'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924035 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'B', 'basic_category': 'bakery', 'category': 'bakery', 'street': 'Rue A 3', 'postcode': '1000'}", **h3_b},
        ], resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")
        self.given_master_table("t_addr", rows=[
            {"id": "'a_box'", "entity_id": "'a_box'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924050 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue A', 'street_fr': 'Rue A', 'street_nl': 'Straat A', 'number': '10', 'unit': 'BTE 12', 'postcode': '1000'}", **h3_b},
            {"id": "'a_h1'", "entity_id": "'a_h1'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924065 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue A', 'street_fr': 'Rue A', 'street_nl': 'Straat A', 'number': '12', 'unit': 'A.302', 'postcode': '1000'}", **h3_b},
            {"id": "'a_h2'", "entity_id": "'a_h2'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924065 3093006)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue A', 'street_fr': 'Rue A', 'street_nl': 'Straat A', 'number': '12', 'unit': 'A.304', 'postcode': '1000'}", **h3_b},
            {"id": "'a_px'", "entity_id": "'a_px'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924080 3093005)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue A', 'street_fr': 'Rue A', 'street_nl': 'Straat A', 'number': '14', 'unit': 'RC+4', 'postcode': '1000'}", **h3_b},
        ], resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")
        self.given_table("t_mags", ParquetContractValidator.get_road_magnets_res12_contract(metric_crs="EPSG:3035"), rows=[{
            "magnet_id": "'m1'", "h3_res12": str(c12), "h3_res11": str(c11), "h3_res9": str(c9), "h3_res8": str(c8),
            "div_hash_id": "1", "segment_id": "'s1'", "road_class": "'residential'", "street_fr": "'Rue A'", "street_nl": "'Straat A'",
            "street_norm_fr": "'a'", "street_norm_nl": "'a'", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924035 3093015)'))::GEOMETRY('EPSG:3035')",
        }])
        self.given_table("t_topo", ParquetContractValidator.get_road_topology_res12_contract(metric_crs="EPSG:3035"), rows=[{
            "segment_id": "'s1'", "h3_res12": str(c12), "h3_res11": str(c11), "h3_res9": str(c9), "h3_res8": str(c8),
            "road_class": "'residential'", "street_fr": "'Rue A'", "street_nl": "'Straat A'", "street_norm_fr": "'a'", "street_norm_nl": "'a'",
            "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093015, 3924085 3093015)'))::GEOMETRY('EPSG:3035')",
        }])
        pq_bld, pq_poi, pq_addr, pq_mags, pq_topo = ((s19_dir / f"in_{k}.parquet").as_posix() for k in ("bld", "poi", "addr", "mags", "topo"))
        for tbl, pq in (("t_bld", pq_bld), ("t_poi", pq_poi), ("t_addr", pq_addr), ("t_mags", pq_mags), ("t_topo", pq_topo)):
            self.db.execute(f"COPY {tbl} TO '{pq}' (FORMAT PARQUET)")

        flt = {"buildings_building": f"read_parquet('{pq_bld}')", "places_place": f"read_parquet('{pq_poi}')", "addresses_address": f"read_parquet('{pq_addr}')"}
        proc19 = SnapFacadeEntitiesRes12Processor(self.db, config=self.config)
        proc19.process_snap_facade_entities_res12(flt, f"read_parquet('{pq_bld}')", f"read_parquet('{pq_mags}')", f"read_parquet('{pq_topo}')", "o_feat", "o_stats", "o_b3d")
        res19 = {r[0]: (r[1], float(r[2]), float(r[3])) for r in self.db.execute("SELECT entity_id, primary_cat, est_floors, bld_3d_conf FROM o_b3d").fetchall()}
        assert res19["b_med"] == ("medical", 3.0, 0.35) and res19["b_rel"] == ("religious", 2.0, 0.35) and res19["b_def"] == ("commercial", 3.0, 0.35)
        assert res19["b_box"] == ("residential", 2.0, 0.35) and res19["b_hun"] == ("residential", 4.0, 0.95) and res19["b_pfx"] == ("residential", 5.0, 0.95)
        assert res19["b_zfl"] == ("residential", 2.0, 0.35) and res19["b_lowh"] == ("residential", 1.0, 1.0)
        _, rep19_txt = proc19.generate_facade_snapping_audit_report(s19_dir, "o_feat", "o_stats", "o_b3d")
        rep19_str = rep19_txt.read_text(encoding="utf-8")
        assert "PROBE_UNSNAPPED_ENTITIES_BY_ROLE" in rep19_str and "h3_hierarchy_violations=0" in rep19_str
        inv_pq = (s19_dir / "reports" / "audit_tuples_inventory_stage19.parquet").as_posix()
        h3_v = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{inv_pq}') WHERE distinct_res9 > distinct_res10 OR distinct_res10 > distinct_res11").fetchone()
        assert h3_v is not None and int(h3_v[0]) == 0

        # CSV override sensitivity in Stage 19 + Stage 21 fallback & mixed offset
        ov_poi, ov_b3d = self.tmp_path / "ov_poi_to_bld.csv", self.tmp_path / "ov_b3d_rules.csv"
        ov_poi.write_text(Path("config/csv/poi_to_building_cat_cfg.csv").read_text(encoding="utf-8").replace(",DEFAULT,commercial,999,", ",DEFAULT,industrial,999,"), encoding="utf-8")
        ov_b3d.write_text(
            Path("config/csv/building_3d_rules_cfg.csv").read_text(encoding="utf-8")
            .replace(",default_floors_residential,DEFAULT,2.0,0.0,", ",default_floors_residential,DEFAULT,4.0,0.0,")
            .replace(",conf_fallback,NONE,0.35,0.0,", ",conf_fallback,NONE,0.55,0.0,"),
            encoding="utf-8",
        )
        self.config["snap_facade_entities_res12.poi_to_building_cat_cfg_csv"] = ov_poi.as_posix()
        self.config["snap_facade_entities_res12.building_3d_rules_cfg_csv"] = ov_b3d.as_posix()
        proc19_ov = SnapFacadeEntitiesRes12Processor(self.db, config=self.config)
        proc19_ov.process_snap_facade_entities_res12(flt, f"read_parquet('{pq_bld}')", f"read_parquet('{pq_mags}')", f"read_parquet('{pq_topo}')", "o_feat2", "o_stats2", "o_b3d2")
        res19_ov = {r[0]: (r[1], float(r[2]), float(r[3])) for r in self.db.execute("SELECT entity_id, primary_cat, est_floors, bld_3d_conf FROM o_b3d2").fetchall()}
        assert res19_ov["b_def"] == ("industrial", 4.0, 0.55) and res19_ov["b_box"] == ("residential", 4.0, 0.55)

        self.config["build_daas_index_res12.building_3d_rules_cfg_csv"] = ov_b3d.as_posix()
        proc21_fb = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc21_fb.process_daas_index_res12(f"read_parquet('{pq_mags}')", None, None, None, None, None, f"read_parquet('{pq_bld}')", {}, "o_idx_fb")
        fb_row = self.db.execute("SELECT conf_3d_morpho, floor_area_ratio_3d FROM o_idx_fb").fetchone()
        assert fb_row is not None and abs(float(fb_row[0]) - 0.55) < 1e-4 and float(fb_row[1]) > 0.0

        self.given_table("t_mixed_b3d", ParquetContractValidator.get_building_3d_bosa_res12_contract(metric_crs="EPSG:3035"), rows=[{
            "entity_id": "'b_mix'", "primary_cat": "'commercial'", "secondary_cat": "'shop'", "tuple_slug": "'bld_commercial__shop'",
            "is_residential_locked": "FALSE", "n_units": "1", "area_2d_m2": "100.0", "est_floors": "4.0", "bld_3d_conf": "0.95",
            "h3_res12": str(c12), "h3_res11": str(c11), "h3_res9": str(c9), "geometry": "ST_Multi(ST_GeomFromText('POINT(3924035 3093015)'))::GEOMETRY('EPSG:3035')",
        }])
        for v in ("tmp_magnet_bosa_stats", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v}")
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12(f"read_parquet('{pq_mags}')", None, None, "t_mixed_b3d", None, None, None, {}, "o_idx_m1")
        ov_mix = self.tmp_path / "ov_b3d_mix.csv"
        ov_mix.write_text(Path("config/csv/building_3d_rules_cfg.csv").read_text(encoding="utf-8").replace(",mixed_ground_floor_offset,NONE,1.0,1.0,", ",mixed_ground_floor_offset,NONE,2.0,1.0,"), encoding="utf-8")
        self.config["build_daas_index_res12.building_3d_rules_cfg_csv"] = ov_mix.as_posix()
        for v in ("tmp_magnet_bosa_stats", "tmp_magnet_nuisances"):
            self.db.execute(f"DROP VIEW IF EXISTS {v}")
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12(f"read_parquet('{pq_mags}')", None, None, "t_mixed_b3d", None, None, None, {}, "o_idx_m2")
        p1, p2 = self.db.execute("SELECT residential_purity_3d FROM o_idx_m1").fetchone(), self.db.execute("SELECT residential_purity_3d FROM o_idx_m2").fetchone()
        assert p1 is not None and p2 is not None and abs(float(p1[0]) - 0.75) < 1e-4 and abs(float(p2[0]) - 0.50) < 1e-4

        # Multi-country SSOT CSVs (FR/NL/LU/DE/BE) + CASE country_iso2 unit routing + mailbox counting
        self.config["snap_facade_entities_res12.poi_to_building_cat_cfg_csv"] = "config/csv/poi_to_building_cat_cfg.csv"
        self.config["snap_facade_entities_res12.building_3d_rules_cfg_csv"] = "config/csv/building_3d_rules_cfg.csv"
        assert len(proc19.load_cfg_csv_to_temp_table("prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_hyg_be")) == 6
        assert len(proc19.load_cfg_csv_to_temp_table("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_br_be")) == 162
        self.config["global.active_countries"] = ["*", "BE", "NL"]
        nl_hyg = proc19.load_cfg_csv_to_temp_table("prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_hyg_nl")
        assert len(nl_hyg) == 10 and {"HYG_TOWN_HALL_NL", "HYG_GOV_OFFICE_NL", "HYG_HOSPITAL_NL", "HYG_GROCERY_NL"}.issubset(nl_hyg)
        for rid, sample in (("HYG_HOSPITAL_NL", "MUMC+"), ("HYG_TOWN_HALL_NL", "Gemeentehuis Maastricht"), ("HYG_GROCERY_NL", "Albert Heijn"), ("HYG_GROCERY_NL", "Jumbo"), ("HYG_GROCERY_NL", "Dirk")):
            m = self.db.execute("SELECT regexp_matches(LOWER(?), ?)", [sample, nl_hyg[rid]["include_name_regex"]]).fetchone()
            assert m is not None and bool(m[0])

        self.config["global.active_countries"] = ["*", "BE", "FR", "NL", "LU", "DE"]
        all_br = proc19.load_cfg_csv_to_temp_table("build_daas_index_res12.brands_affluence_cfg_csv", "tmp_br_all")
        assert len(all_br) == 225 and all(b in all_br for b in ("e.leclerc", "monoprix", "boulanger", "albert heijn", "jumbo", "etos", "cactus", "pall center", "fischer", "rewe", "edeka", "dm", "rossmann"))
        assert all(all_br[g]["requires_brand_or_exact"] == "true" for g in ("dm", "boulanger", "fischer"))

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
            ("b_nl_hl", "NL", 3924120, [("a", 11)], (2.0, 0.35, 1, 1)),
            ("b_nl_g1", "NL", 3924132, [("g1", 12)], (2.0, 0.35, 1, 1)),
            ("b_be_bte", "BE", 3924144, [("BTE 1", 13), ("BTE 2", 13)], (2.0, 0.80, 2, 2)),
        ]
        self.given_master_table("t_bld_mc", rows=[
            {"id": f"'{bid}'", "entity_id": f"'{bid}'", "has_name": "FALSE", "geometry": poly(x0, 3093000), "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'apartments'}", **h3_b}
            for bid, _, x0, _, _ in mc_specs
        ], resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")
        self.given_master_table("t_addr_mc", rows=[
            {"id": f"'a_{bid}_{i}'", "entity_id": f"'a_{bid}_{i}'", "has_name": "TRUE", "geometry": f"ST_Multi(ST_GeomFromText('POINT({x0 + 5} {3093005 + i})'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": f"{{'country': '{c}', 'street': 'Rue A', 'street_fr': 'Rue A', 'street_nl': 'Straat A', 'number': '{hn}', 'unit': '{u}', 'postcode': '1000'}}", **h3_b}
            for bid, c, x0, units, _ in mc_specs for i, (u, hn) in enumerate(units)
        ], resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")
        pq_bld_mc, pq_addr_mc = (s19_dir / "in_bld_mc.parquet").as_posix(), (s19_dir / "in_addr_mc.parquet").as_posix()
        self.db.execute(f"COPY t_bld_mc TO '{pq_bld_mc}' (FORMAT PARQUET)")
        self.db.execute(f"COPY t_addr_mc TO '{pq_addr_mc}' (FORMAT PARQUET)")
        flt_mc = {"buildings_building": f"read_parquet('{pq_bld_mc}')", "addresses_address": f"read_parquet('{pq_addr_mc}')"}
        self.db.execute("DROP VIEW IF EXISTS tmp_bld_3d_enriched; DROP TABLE IF EXISTS tmp_road_magnets")
        proc19_mc = SnapFacadeEntitiesRes12Processor(self.db, config=self.config)
        proc19_mc.process_snap_facade_entities_res12(flt_mc, f"read_parquet('{pq_bld_mc}')", f"read_parquet('{pq_mags}')", f"read_parquet('{pq_topo}')", "o_feat_mc", "o_stats_mc", "o_b3d_mc")
        res_mc = {r[0]: (float(r[1]), float(r[2]), int(r[3]), int(r[4])) for r in self.db.execute("SELECT entity_id, est_floors, bld_3d_conf, n_addrs, n_units FROM o_b3d_mc").fetchall()}
        for bid, _, _, _, exp in mc_specs:
            assert res_mc[bid] == exp, f"{bid}: got {res_mc[bid]} != {exp}"

        # has_unit_3d_signal=False in address_profile_by_cell.parquet disables FR unit floor decoding & unit lock
        ov_prof_dir = self.tmp_path / "ov_mock" / "2026-10-21.0" / "brussels" / "derived" / "profiles"
        ov_prof_dir.mkdir(parents=True, exist_ok=True)
        self.given_parquet("mock_ov_prof", {"country_iso2": "VARCHAR", "has_unit_3d_signal": "BOOLEAN"}, [{"country_iso2": "'FR'", "has_unit_3d_signal": "FALSE"}, {"country_iso2": "'BE'", "has_unit_3d_signal": "TRUE"}], filename=(ov_prof_dir / "address_profile_by_cell.parquet").as_posix())
        self.config["global.overture_base_dir"] = (self.tmp_path / "ov_mock").as_posix()
        self.config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
        self.config["ingest_overture_transit.overture_source_dataset"] = "brussels"
        self.db.execute("DROP VIEW IF EXISTS tmp_bld_3d_enriched; DROP TABLE IF EXISTS tmp_road_magnets")
        SnapFacadeEntitiesRes12Processor(self.db, config=self.config).process_snap_facade_entities_res12(flt_mc, f"read_parquet('{pq_bld_mc}')", f"read_parquet('{pq_mags}')", f"read_parquet('{pq_topo}')", "o_feat_sig", "o_stats_sig", "o_b3d_sig")
        sig_fr = self.db.execute("SELECT est_floors, bld_3d_conf FROM o_b3d_sig WHERE entity_id = 'b_fr_etg'").fetchone()
        sig_be = self.db.execute("SELECT est_floors, bld_3d_conf FROM o_b3d_sig WHERE entity_id = 'b_be_3a'").fetchone()
        assert sig_fr == (2.0, 0.35) and sig_be == (4.0, 0.95)

        # norm_lex (ß -> ss), norm_lex_by_lang (anti-collision) & split_bilingual_by_lang (FR_NL only)
        lex_meta = proc19_mc.register_street_lexical_macro(self.db, self.config, "snap_facade_entities_res12")
        for raw_pc, exp_pc in (("NL-6211 AB", "6211 AB"), ("6211 AB", "6211 AB"), ("L-1234", "1234")):
            got = self.db.execute("SELECT regexp_replace(?, ?, '')", [raw_pc, lex_meta["postcode_clean_re"]]).fetchone()
            assert got is not None and str(got[0]) == exp_pc
        assert self.db.execute("SELECT norm_lex('Hauptstraße'), norm_lex('GROßSTRASSE')").fetchone() == ("haupt", "gross")
        assert self.db.execute("SELECT norm_lex_by_lang('Allée des Champs', 'FR'), norm_lex_by_lang('All Park', 'NL'), norm_lex_by_lang('Am Rathaus', 'DE'), norm_lex_by_lang('Rue Am', 'FR'), norm_lex_by_lang('Ch de Waterloo', 'FR'), norm_lex_by_lang('Ch Street', 'DE')").fetchone() == ("champs", "all", "rathaus", "am", "waterloo", "ch street")
        assert self.db.execute("SELECT split_bilingual_by_lang('Rue A - Straat A', 'FR_NL', 1), split_bilingual_by_lang('Rue A - Straat A', 'FR_NL', 2), split_bilingual_by_lang('Rue Jean - Jacques', 'FR', 1)").fetchone() == ("Rue A", "Straat A", "Rue Jean - Jacques")
