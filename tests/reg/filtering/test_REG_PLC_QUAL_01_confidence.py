# tests/reg/filtering/test_REG_PLC_QUAL_01_confidence.py

from pathlib import Path
import yaml

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegPlcQual01Confidence(BaseGeoETLTest):
    """
    [REG-PLC-QUAL-01] Places Dual-Threshold Quality Filtering (0.70 Standard / 0.50 Medical & Childcare),
    operating_status guard (preserving LU NULL), country-calibrated places_quality_calibration.parquet,
    and Stage 00 brand.wikidata extraction in 04_places_place.yaml.
    """

    def test_REG_PLC_QUAL_01_confidence(self) -> None:
        register_core_spatial_udfs(self.db)
        rows = [
            {"id": "'cafe_valid_090'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'confidence': 0.90}"},
            {"id": "'cafe_low_055'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'confidence': 0.55}"},
            {"id": "'med_rescued_055'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'doctors_office', 'category': 'pediatric_clinic', 'confidence': 0.55}"},
            {"id": "'med_low_040'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'doctors_office', 'category': 'pediatric_clinic', 'confidence': 0.40}"},
        ]
        self.given_master_table("mock_conf", rows=rows, resolutions=[8], include_siblings=False)
        processor = SemanticFilteringProcessor(self.db, config=self.config)
        processor.process_feature("mock_conf", "out_conf", "places", "place")
        self.assert_survives("out_conf", "cafe_valid_090")
        self.assert_eliminated("out_conf", "cafe_low_055")
        self.assert_survives("out_conf", "med_rescued_055")
        self.assert_eliminated("out_conf", "med_low_040")

        # 2. operating_status guard + country-calibrated min_confidence from places_quality_calibration.parquet
        ov_root = self.tmp_path / "ov_qual"
        self.given_parquet(
            "ov_qual_cal",
            ParquetContractValidator.get_places_quality_calibration_contract(),
            rows=[
                {"country_iso2": "'NL'", "basic_category": "'cafe'", "n_places": "100::BIGINT", "conf_p50": "0.603::DOUBLE"},
                {"country_iso2": "'FR'", "basic_category": "'cafe'", "n_places": "100::BIGINT", "conf_p50": "0.636::DOUBLE"},
                {"country_iso2": "'LU'", "basic_category": "'cafe'", "n_places": "100::BIGINT", "conf_p50": "0.800::DOUBLE"},
            ],
            filename="ov_qual/2026-10-21.0/test_ds/derived/profiles/places_quality_calibration.parquet",
        )
        self.given_parquet(
            "ov_div_br",
            ParquetContractValidator.get_overture_division_bridge_contract(),
            rows=[
                {"h3_cell": "101::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_nl'", "country_iso2": "'NL'"},
                {"h3_cell": "102::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_fr'", "country_iso2": "'FR'"},
                {"h3_cell": "103::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_lu'", "country_iso2": "'LU'"},
                {"h3_cell": "104::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_z_lu'", "country_iso2": "'LU'"},
                {"h3_cell": "104::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_a_nl'", "country_iso2": "'NL'"},
                {"h3_cell": "105::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_z_nl'", "country_iso2": "'NL'"},
                {"h3_cell": "105::BIGINT", "hierarchy_level": "4::INTEGER", "division_id": "'d_a_lu'", "country_iso2": "'LU'"},
            ],
            filename="ov_qual/2026-10-21.0/test_ds/derived/divisions/division_h3_res9_bridge.parquet",
        )
        cal_contract = dict(ParquetContractValidator.get_master_schema_contract([8], include_siblings=False))
        cal_contract["misc"] = "STRUCT(basic_category VARCHAR, category VARCHAR, operating_status VARCHAR, confidence DOUBLE)"
        self.given_table(
            "mock_cal",
            cal_contract,
            rows=[
                {"id": "'nl_062'", "h3_cell": "101::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'open', 'confidence': 0.62}"},
                {"id": "'fr_062'", "h3_cell": "102::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'open', 'confidence': 0.62}"},
                {"id": "'lu_062'", "h3_cell": "103::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': NULL, 'confidence': 0.62}"},
                {"id": "'fr_075'", "h3_cell": "102::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'temporarily_closed', 'confidence': 0.75}"},
                {"id": "'lu_075'", "h3_cell": "103::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649040 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': NULL, 'confidence': 0.75}"},
                {"id": "'lu_null_085'", "h3_cell": "103::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649050 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': NULL, 'confidence': 0.85}"},
                {"id": "'nl_closed_095'", "h3_cell": "101::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649060 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'permanently_closed', 'confidence': 0.95}"},
                {"id": "'border_104_nl_065'", "h3_cell": "104::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649070 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'open', 'confidence': 0.65}"},
                {"id": "'border_105_lu_065'", "h3_cell": "105::BIGINT", "geometry": "ST_Multi(ST_GeomFromText('POINT(649080 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'operating_status': 'open', 'confidence': 0.65}"},
            ],
        )
        cfg_cal = {**self.config, "global.overture_base_dir": ov_root.as_posix(), "ingest_overture_transit.overture_release": "2026-10-21.0", "ingest_overture_transit.overture_source_dataset": "test_ds"}
        SemanticFilteringProcessor(self.db, config=cfg_cal).process_feature("mock_cal", "out_cal", "places", "place")
        for keep_id in ("nl_062", "fr_075", "lu_null_085", "border_104_nl_065"):
            self.assert_survives("out_cal", keep_id)
        for drop_id in ("fr_062", "lu_062", "lu_075", "nl_closed_095", "border_105_lu_065"):
            self.assert_eliminated("out_cal", drop_id)

        # 3. Stage 00 brand.wikidata extraction in 04_places_place.yaml
        raw_contract = {
            "id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))",
            "taxonomy": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR", "operating_status": "VARCHAR",
            "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
            "websites": "VARCHAR[]", "emails": "VARCHAR[]", "socials": "VARCHAR[]", "phones": "VARCHAR[]", "confidence": "DOUBLE",
        }
        raw_pq = self.given_parquet(
            "raw_places_wd_tbl",
            raw_contract,
            rows=[{
                "id": "'p_wd_1'", "geometry": "ST_GeomFromText('POINT(4.3500 50.8120)')", "version": "1",
                "names": "{'primary': 'Delhaize Test', 'common': MAP {'fr': 'Delhaize Test'}}",
                "brand": "{'wikidata': 'Q483551', 'names': {'primary': 'Delhaize'}}",
                "taxonomy": "{'primary': 'grocery_store'}", "basic_category": "'food_and_beverage_store'",
                "operating_status": "'open'", "addresses": "[{'freeform': 'Rue Test 1', 'locality': 'Uccle', 'postcode': '1180', 'region': 'BE-BRU'}]",
                "websites": "[]::VARCHAR[]", "emails": "[]::VARCHAR[]", "socials": "[]::VARCHAR[]", "phones": "[]::VARCHAR[]", "confidence": "0.95::DOUBLE",
            }],
            filename="raw_places_wd.parquet",
        )
        out_pq = self.tmp_path / "out_mapped_wd.parquet"
        places_contract = yaml.safe_load(Path("config/contracts/ingest_overture_transit/04_places_place.yaml").read_text(encoding="utf-8"))["contracts"][0]
        SemanticMappingProcessor(self.db, config=self.config).process_raw_download(raw_pq, out_pq, places_contract)
        wd_row = self.db.execute(f"SELECT misc.brand, misc.brand_wikidata FROM read_parquet('{out_pq.as_posix()}') WHERE id = 'p_wd_1'").fetchone()
        assert wd_row == ("Delhaize", "Q483551")

        # 4. [REG-FLT-SEM-01] UTF-8 word boundary class (ß / œ) preventing false brand rescue
        rescue_contract = dict(ParquetContractValidator.get_master_schema_contract([8], include_siblings=False))
        rescue_contract["misc"] = "STRUCT(basic_category VARCHAR, category VARCHAR, brand VARCHAR, name VARCHAR, confidence DOUBLE)"
        self.given_table(
            "mock_utf8_rescue",
            rescue_contract,
            rows=[
                {"id": "'poi_sz_false'", "h3_cell": "201::BIGINT", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649100 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': NULL, 'category': NULL, 'brand': NULL, 'name': 'Großing Haus', 'confidence': 0.90}"},
                {"id": "'poi_oe_false'", "h3_cell": "202::BIGINT", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649110 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': NULL, 'category': NULL, 'brand': NULL, 'name': 'Bœing Café', 'confidence': 0.90}"},
                {"id": "'poi_ing_true'", "h3_cell": "203::BIGINT", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649120 665000)'))", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': NULL, 'category': NULL, 'brand': NULL, 'name': 'ING Bruxelles', 'confidence': 0.90}"},
            ],
        )
        processor.process_feature("mock_utf8_rescue", "out_utf8_rescue", "places", "place")
        self.assert_eliminated("out_utf8_rescue", "poi_sz_false")
        self.assert_eliminated("out_utf8_rescue", "poi_oe_false")
        self.assert_survives("out_utf8_rescue", "poi_ing_true")

        # 5. [REG-SUPER-02] Pre-prefix/suffix TRIM() in norm_lex & norm_lex_by_lang
        processor.register_street_lexical_macro(self.db, self.config, "build_road_magnets_res12")
        lex_res = self.db.execute(
            "SELECT norm_lex('  (Rue) de la Loi - '), norm_lex('L''Avenue Louise'), norm_lex_by_lang('  (Rue) de la Loi - ', 'FR')"
        ).fetchone()
        assert lex_res == ("loi", "louise", "loi")
