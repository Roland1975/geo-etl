# tests/reg/filtering/test_REG_FLT_SEM_01_brands_lexical_rescue_false_positives.py

import csv
from pathlib import Path

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.mixins.build_daas_index_res12.mixin_daas_index_variables import VALID_BRAND_KINDS
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01BrandsLexicalRescueFalsePositives(BaseGeoETLTest):
    """[REG-FLT-SEM-01] & [REG-SUPER-02] SSOT brands_affluence_cfg.csv & Stage 21 brand word-boundary false-positive guard."""

    def test_REG_FLT_SEM_01_brands_lexical_rescue_false_positives(self) -> None:
        raw_lines = [
            ln
            for ln in Path("config/csv/brands_affluence_cfg.csv").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
        ]
        br_rows = list(csv.DictReader(raw_lines))
        assert len(br_rows) == 269
        assert all(
            len(r) == 12
            and r["country_iso2"] in ("*", "BE", "FR", "NL", "LU", "DE")
            and r["brand_kind"] in VALID_BRAND_KINDS
            and all(str(v or "").strip() != "" for v in r.values())
            for r in br_rows
        )
        br_map = {r["brand_pattern"]: r for r in br_rows}
        assert len(br_map) == 269
        for ev_pat in ("allego", "fastned", "charging station"):
            assert (br_map[ev_pat]["brand_kind"], float(br_map[ev_pat]["gravity_weight"])) == ("EV_CHARGING", 0.20)
        for bet_pat in ("ladbrokes", "circus"):
            assert (br_map[bet_pat]["brand_kind"], float(br_map[bet_pat]["gravity_weight"])) == ("BETTING_GAMBLING", 0.20)
        assert "domino" not in br_map and "domino's" in br_map
        assert br_map["domino's"]["requires_brand_or_exact"] == "false"
        assert br_map["gamma"]["requires_brand_or_exact"] == "true"
        assert br_map["ladbrokes"]["fallback_basic_category"] == "NONE"
        assert br_map["ladbrokes"]["fallback_category"] == "NONE"
        assert br_map["ladbrokes"]["enabled"] == "true"
        for b_pat in ("bnp", "ing", "rabobank", "spuerkeess", "sparkasse", "volksbank", "banque raiffeisen"):
            assert (br_map[b_pat]["fallback_basic_category"], br_map[b_pat]["fallback_category"]) == ("bank_or_credit_union", "bank")
        for c_pat in ("crèche", "kinderopvang"):
            assert (br_map[c_pat]["fallback_basic_category"], br_map[c_pat]["fallback_category"]) == ("family_service", "child_care_and_day_care")
        for d_pat in ("docteur", "huisarts"):
            assert (br_map[d_pat]["fallback_basic_category"], br_map[d_pat]["fallback_category"]) == ("diagnostics_imaging_or_lab_service", "doctors_office")
        for p_pat in ("bpost", "deutsche post", "post luxembourg"):
            assert (br_map[p_pat]["fallback_basic_category"], br_map[p_pat]["fallback_category"]) == ("shipping_or_delivery_service", "post_office")
        assert all(br_map[g]["country_iso2"] == "*" for g in ("auchan", "monoprix", "spar", "globus"))
        assert all(br_map[g]["fallback_category"] == "grocery_store" for g in ("alima", "alnatura"))
        assert all(br_map[g]["requires_brand_or_exact"] == "true" for g in ("obi", "tedi", "spar", "globus"))
        new_homonyms = ("c a", "orange", "plus", "müller", "mueller", "toom", "douglas", "cora", "match")
        assert all(br_map[h]["requires_brand_or_exact"] == "true" for h in new_homonyms)
        assert sum(1 for r in br_rows if r["requires_brand_or_exact"] == "true") == 29
        assert all(p in br_map for p in ("basic fit", "domino s", "c a", "eat happy", "hans anders", "hunkemöller", "hunkemoller", "tchibo", "gamm vert", "coolblue", "media markt", "mediamarkt", "maxi zoo"))

        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        c_row = self.db.execute("SELECT h3_latlng_to_cell_udf(50.812, 4.355, 12)::BIGINT, h3_latlng_to_cell_udf(50.812, 4.355, 10)::BIGINT, h3_latlng_to_cell_udf(50.812, 4.355, 9)::BIGINT, h3_latlng_to_cell_udf(50.812, 4.355, 8)::BIGINT").fetchone()
        assert c_row is not None
        c12, c10, c9, c8 = (int(v) for v in c_row)
        self.given_table("mags_br", ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_road_magnets_res12"), [{"magnet_id": "'m1'", "h3_res12": str(c12), "h3_res10": str(c10), "h3_res9": str(c9), "h3_res8": str(c8), "road_class": "'residential'", "geometry": "ST_Multi(ST_Point(3924000, 3093000))"}])
        self.given_table(
            "pois_br",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)"},
            rows=[
                {"id": "'fp_domino'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Domino Dagcentrum'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'community_services'", "taxonomy": "{'primary': 'community_center'}"},
                {"id": "'fp_gamma_gt'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Gamma GT'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'restaurant'}"},
                {"id": "'fp_orange'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Hotel Orange'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'hotel'", "taxonomy": "{'primary': 'hotel'}"},
                {"id": "'fp_plus'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Café Plus'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'restaurant'}"},
                {"id": "'fp_match'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Club Match'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'bar'", "taxonomy": "{'primary': 'bar'}"},
                {"id": "'fp_douglas'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Villa Douglas'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'hotel'", "taxonomy": "{'primary': 'hotel'}"},
                {"id": "'fp_ca'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'C A Conseils'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'financial_service'", "taxonomy": "{'primary': 'financial_service'}"},
                {"id": "'tp_dominos'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Domino''s Pizza'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'pizza_restaurant'}"},
                {"id": "'tp_domino_s'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Domino s Pizza'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'pizza_restaurant'}"},
                {"id": "'tp_basic_fit'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Basic Fit'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'gym'", "taxonomy": "{'primary': 'gym'}"},
                {"id": "'tp_orange_shop'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Orange Shop'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Orange'}}", "basic_category": "'electronics_store'", "taxonomy": "{'primary': 'electronics_store'}"},
                {"id": "'tp_orange_cat'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Orange Shop'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'electronics_store'", "taxonomy": "{'primary': 'electronics_store'}"},
                {"id": "'tp_gamma_hw'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'GAMMA Anderlecht'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'hardware_home_and_garden_store'", "taxonomy": "{'primary': 'hardware_store'}"},
                {"id": "'tp_ladbrokes'", "geometry": "ST_GeomFromText('POINT(4.355 50.812)')", "names": "{'primary': 'Ladbrokes.be'}", "brand": "{'wikidata': NULL, 'names': {'primary': 'Ladbrokes.be'}}", "basic_category": "'bar'", "taxonomy": "{'primary': 'bar'}"},
            ],
        )
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12("mags_br", None, None, None, None, None, None, {"places_place": "pois_br"}, "out_br_idx")
        rows_cls = {str(r[0]): (str(r[1]), bool(r[2]), str(r[3]), float(r[4])) for r in self.db.execute("SELECT entity_id, affluence_tier, is_chain, brand_kind, gravity_weight FROM tmp_poi_brands_classified").fetchall()}
        for fp_id in ("fp_domino", "fp_gamma_gt", "fp_orange", "fp_plus", "fp_match", "fp_douglas", "fp_ca"):
            assert rows_cls[fp_id][:2] == ("neutral", False) and rows_cls[fp_id][3] == 1.0
        assert rows_cls["tp_dominos"][:2] == ("discount", True) and rows_cls["tp_domino_s"][:2] == ("discount", True)
        assert rows_cls["tp_basic_fit"][:2] == ("premium", True) and rows_cls["tp_gamma_hw"][:2] == ("discount", True) and rows_cls["tp_ladbrokes"][:2] == ("discount", True)
        assert rows_cls["tp_orange_shop"] == ("neutral", True, "RETAIL_LOCOMOTIVE", 1.40)
        assert rows_cls["tp_orange_cat"][2:] == ("RETAIL_LOCOMOTIVE", 1.40)
