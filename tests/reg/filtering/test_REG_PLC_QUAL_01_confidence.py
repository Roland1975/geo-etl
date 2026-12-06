# tests/reg/filtering/test_REG_PLC_QUAL_01_confidence.py

from pathlib import Path
import yaml

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegPlcQual01Confidence(BaseGeoETLTest):
    """
    [REG-PLC-QUAL-01] Places Dual-Threshold Quality Filtering (0.70 Standard / 0.50 Medical & Childcare),
    operating_status guard (preserving NULL & open), 04_places_place.yaml brand.wikidata contract,
    UTF-8 word-boundary guard (ß/œ), and pre-prefix/suffix TRIM() in norm_lex & norm_lex_by_lang.
    """

    def test_REG_PLC_QUAL_01_confidence(self) -> None:
        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        to_wgs = lambda w: f"ST_Transform(ST_GeomFromText('{w}'), 'EPSG:3035', 'OGC:CRS84', true)"
        self.given_table("raw_rd", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"}, [{"id": "'r1'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924080 3093000)"), "names": "{'primary': 'Rue A'}", "class": "'residential'", "subclass": "'street'"}])
        self.given_table(
            "raw_pl",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "operating_status": "VARCHAR", "confidence": "DOUBLE"},
            rows=[
                {"id": "'cafe_valid_090'", "geometry": to_wgs("POINT(3924010 3093005)"), "names": "{'primary': 'Cafe A'}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'coffee_shop'}", "operating_status": "'open'", "confidence": "0.90"},
                {"id": "'cafe_low_055'", "geometry": to_wgs("POINT(3924020 3093005)"), "names": "{'primary': 'Cafe Low'}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'coffee_shop'}", "operating_status": "'open'", "confidence": "0.55"},
                {"id": "'med_rescued_055'", "geometry": to_wgs("POINT(3924030 3093005)"), "names": "{'primary': 'Med OK'}", "basic_category": "'doctors_office'", "taxonomy": "{'primary': 'pediatric_clinic'}", "operating_status": "'open'", "confidence": "0.55"},
                {"id": "'med_low_040'", "geometry": to_wgs("POINT(3924040 3093005)"), "names": "{'primary': 'Med Low'}", "basic_category": "'doctors_office'", "taxonomy": "{'primary': 'pediatric_clinic'}", "operating_status": "'open'", "confidence": "0.40"},
                {"id": "'lu_null_085'", "geometry": to_wgs("POINT(3924050 3093005)"), "names": "{'primary': 'Cafe LU'}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'coffee_shop'}", "operating_status": "NULL", "confidence": "0.85"},
                {"id": "'nl_closed_095'", "geometry": to_wgs("POINT(3924060 3093005)"), "names": "{'primary': 'Cafe Closed'}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'coffee_shop'}", "operating_status": "'permanently_closed'", "confidence": "0.95"},
            ],
        )
        for t in ("raw_lu", "raw_bl", "raw_ad"):
            self.given_table(t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])
        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        proc50 = OvertureMorphologyStoreProcessor(self.db, config=self.config)
        proc50.process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"}, "raw_div", {}, None, out_t)

        for keep_id in ("cafe_valid_090", "med_rescued_055", "lu_null_085"):
            self.assert_survives("tmp_ov_flt_poi", keep_id)
        for drop_id in ("cafe_low_055", "med_low_040", "nl_closed_095"):
            self.assert_eliminated("tmp_ov_flt_poi", drop_id)

        # 2. Preserved SSOT contract 04_places_place.yaml brand.wikidata extraction
        places_yaml = yaml.safe_load(Path("config/contracts/ingest_overture_transit/04_places_place.yaml").read_text(encoding="utf-8"))["contracts"][0]
        assert "brand.wikidata" in places_yaml["semantic_mapping"]["misc"]["brand_wikidata"]["path"]

        # 3. [REG-FLT-SEM-01] UTF-8 word boundary class (ß / œ) preventing false brand matches
        self.given_table(
            "pois_utf8",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)"},
            rows=[
                {"id": "'poi_sz_false'", "geometry": to_wgs("POINT(3924010 3093005)"), "names": "{'primary': 'Großing Haus'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'cafe'}"},
                {"id": "'poi_oe_false'", "geometry": to_wgs("POINT(3924012 3093005)"), "names": "{'primary': 'Bœing Café'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'cafe'", "taxonomy": "{'primary': 'cafe'}"},
                {"id": "'poi_ing_true'", "geometry": to_wgs("POINT(3924014 3093005)"), "names": "{'primary': 'ING Bruxelles'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'bank_or_credit_union'", "taxonomy": "{'primary': 'bank'}"},
            ],
        )
        BuildDaasIndexRes12Processor(self.db, config=self.config).process_daas_index_res12("ov_mag", None, None, None, None, None, None, {"places_place": "pois_utf8"}, "out_utf8_idx")
        tiers = {str(r[0]): str(r[1]) for r in self.db.execute("SELECT entity_id, affluence_tier FROM tmp_poi_brands_classified").fetchall()}
        assert tiers == {"poi_sz_false": "neutral", "poi_oe_false": "neutral", "poi_ing_true": "premium"}

        # 4. [REG-SUPER-02] Pre-prefix/suffix TRIM() in norm_lex & norm_lex_by_lang
        proc50.register_street_lexical_macro(self.db, self.config, "overture_build_morphology_store")
        lex_res = self.db.execute(
            "SELECT norm_lex('  (Rue) de la Loi - '), norm_lex('L''Avenue Louise'), norm_lex_by_lang('  (Rue) de la Loi - ', 'FR')"
        ).fetchone()
        assert lex_res == ("loi", "louise", "loi")
