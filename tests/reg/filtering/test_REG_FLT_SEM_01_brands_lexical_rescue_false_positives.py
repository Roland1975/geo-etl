# tests/reg/filtering/test_REG_FLT_SEM_01_brands_lexical_rescue_false_positives.py

import csv
from pathlib import Path

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01BrandsLexicalRescueFalsePositives(BaseGeoETLTest):
    """[REG-FLT-SEM-01] & [REG-SUPER-02] Stage 12 brand lexical rescue false-positive purge (domino's, gamma, ladbrokes)."""

    def test_REG_FLT_SEM_01_brands_lexical_rescue_false_positives(self) -> None:
        raw_lines = [
            ln
            for ln in Path("config/csv/brands_affluence_cfg.csv").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
        ]
        br_rows = list(csv.DictReader(raw_lines))
        assert len(br_rows) == 225
        assert all(len(r) == 11 and r["country_iso2"] in ("*", "BE", "FR", "NL", "LU", "DE") and all(str(v or "").strip() != "" for v in r.values()) for r in br_rows)
        br_map = {r["brand_pattern"]: r for r in br_rows}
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

        rows = [
            {
                "id": "'cat_dominos_rest'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649060 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Domino''s Pizza', 'name_de': '', 'brand': '', 'basic_category': 'restaurant', 'category': 'pizza_restaurant', 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'cat_gamma_hw'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649070 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'GAMMA Anderlecht', 'name_de': NULL, 'brand': '', 'basic_category': 'hardware_home_and_garden_store', 'category': 'hardware_store', 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'fp_domino_dagcentrum'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Domino Dagcentrum', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.90}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'fp_gamma_gt'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Gamma GT', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.92}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'fp_ladbrokes_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Ladbrokes.be', 'name_de': NULL, 'brand': 'Ladbrokes.be', 'basic_category': NULL, 'category': NULL, 'confidence': 0.95}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_dominos_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Domino''s Pizza', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_gamma_exact_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649040 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'GAMMA', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_gamma_brand_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649050 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'GAMMA Be', 'name_de': NULL, 'brand': 'GAMMA', 'basic_category': NULL, 'category': NULL, 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_name_de_lidl_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649080 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': NULL, 'name_de': 'Lidl Aachen', 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.91}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_bank_bnp_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649090 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'BNP Paribas Fortis De Wand', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.90}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_creche_lowconf_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649100 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Crèche Les Lutins', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.55}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_doc_lowconf_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649110 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Docteur Laurence Walon', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.66}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'fp_huisarts_sub50_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649120 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Huisarts in beeld', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.34}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'tp_bpost_null'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649130 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'bpost Pakjespunt', 'name_de': NULL, 'brand': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.77}",
                "h3_res8": "[123]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_brands_fp", rows=rows, resolutions=[8], include_siblings=False)

        proc = SemanticFilteringProcessor(self.db, config=self.config)
        proc.process_feature("mock_brands_fp", "out_brands_fp", "places", "place")

        for fp_id in ("fp_domino_dagcentrum", "fp_gamma_gt", "fp_ladbrokes_null", "fp_huisarts_sub50_null"):
            self.assert_eliminated("out_brands_fp", fp_id)
        for tp_id in ("tp_dominos_null", "tp_gamma_exact_null", "tp_gamma_brand_null", "tp_name_de_lidl_null", "tp_bank_bnp_null", "tp_creche_lowconf_null", "tp_doc_lowconf_null", "tp_bpost_null", "cat_dominos_rest", "cat_gamma_hw"):
            self.assert_survives("out_brands_fp", tp_id)

        cats_by_id = {
            str(r[0]): (str(r[1]), str(r[2]))
            for r in self.db.execute("SELECT id, misc.basic_category, misc.category FROM out_brands_fp").fetchall()
        }
        assert cats_by_id["tp_dominos_null"] == ("fast_food_restaurant", "fast_food_restaurant")
        assert cats_by_id["tp_gamma_exact_null"] == ("hardware_home_and_garden_store", "hardware_store")
        assert cats_by_id["tp_gamma_brand_null"] == ("hardware_home_and_garden_store", "hardware_store")
        assert cats_by_id["tp_name_de_lidl_null"] == ("food_and_beverage_store", "grocery_store")
        assert cats_by_id["tp_bank_bnp_null"] == ("bank_or_credit_union", "bank")
        assert cats_by_id["tp_creche_lowconf_null"] == ("family_service", "child_care_and_day_care")
        assert cats_by_id["tp_doc_lowconf_null"] == ("diagnostics_imaging_or_lab_service", "doctors_office")
        assert cats_by_id["tp_bpost_null"] == ("shipping_or_delivery_service", "post_office")
        assert cats_by_id["cat_dominos_rest"] == ("restaurant", "pizza_restaurant")
        assert cats_by_id["cat_gamma_hw"] == ("hardware_home_and_garden_store", "hardware_store")

        out_pq = self.tmp_path / "places_place.parquet"
        self.db.execute(f"COPY out_brands_fp TO '{out_pq.as_posix()}' (FORMAT PARQUET)")
        proc.generate_filter_2d_audit_report(self.tmp_path, [out_pq])
        rescue_pq = self.tmp_path / "reports" / "audit_filter_low_conf_and_brands_rescue.parquet"
        null_rows = self.db.execute(
            f"SELECT item_key, cnt_primary, cnt_secondary, details FROM read_parquet('{rescue_pq.as_posix()}') "
            "WHERE section = 'AUDIT_NULL_CATEGORY_NAMED_RESCUE'"
        ).fetchall()
        null_by_key = {str(r[0]): (int(r[1]), int(r[2]), str(r[3])) for r in null_rows}
        assert "bar" not in null_by_key
        assert null_by_key["fast_food_restaurant"][:2] == (1, 1)
        assert null_by_key["hardware_home_and_garden_store"][:2] == (2, 2)
        assert null_by_key["bank_or_credit_union"][:2] == (1, 1)
        assert null_by_key["family_service"][:2] == (1, 1)
        assert null_by_key["diagnostics_imaging_or_lab_service"][:2] == (2, 1)
        assert null_by_key["shipping_or_delivery_service"][:2] == (1, 1)
        rescued_samples = " | ".join(v[2] for k, v in null_by_key.items() if not k.startswith("<"))
        for fp_name in ("Domino Dagcentrum", "Gamma GT", "Ladbrokes.be"):
            assert fp_name not in rescued_samples
