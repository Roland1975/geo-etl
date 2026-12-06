# tests/reg/filtering/test_REG_FLT_SEM_01_places_bilevel.py

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01PlacesBilevel(BaseGeoETLTest):
    """[REG-FLT-SEM-01], [REG-PLC-QUAL-01], [GLOBAL-ARC-12], [GLOBAL-ARC-15] & [GLOBAL-ARC-20] Bi-level Semantic Filtering & SSOT Filter Mappings."""

    def test_REG_FLT_SEM_01_semantic(self) -> None:
        mappings = ParquetContractValidator.get_semantic_filter_mappings()
        assert mappings["places_place"] == "basic_category"
        assert mappings["buildings_building"] == "subtype"
        assert mappings["base_land_use"] == "subtype"

        self.config["global.metric_crs"] = "EPSG:3035"
        to_wgs = lambda w: f"ST_Transform(ST_GeomFromText('{w}'), 'EPSG:3035', 'OGC:CRS84', true)"
        self.given_table("raw_rd", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"}, [{"id": "'r1'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924060 3093000)"), "names": "{'primary': 'Rue A'}", "class": "'residential'", "subclass": "'street'"}])
        self.given_table(
            "raw_pl",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "operating_status": "VARCHAR", "confidence": "DOUBLE"},
            rows=[
                {"id": "'valid'", "geometry": to_wgs("POINT(3924010 3093005)"), "names": "{'primary': 'Trattoria Roma'}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'italian_restaurant'}", "operating_status": "'open'", "confidence": "0.90"},
                {"id": "'bad'", "geometry": to_wgs("POINT(3924020 3093005)"), "names": "{'primary': 'Auto Repair'}", "basic_category": "'automotive_repair'", "taxonomy": "{'primary': 'car_repair'}", "operating_status": "'open'", "confidence": "0.90"},
                {"id": "'rescued_med_055'", "geometry": to_wgs("POINT(3924030 3093005)"), "names": "{'primary': 'Cabinet Docteur Uccle'}", "basic_category": "'doctors_office'", "taxonomy": "{'primary': 'doctors_office'}", "operating_status": "'open'", "confidence": "0.55"},
                {"id": "'low_conf_retail_055'", "geometry": to_wgs("POINT(3924040 3093005)"), "names": "{'primary': 'Bistro LowConf'}", "basic_category": "'restaurant'", "taxonomy": "{'primary': 'italian_restaurant'}", "operating_status": "'open'", "confidence": "0.55"},
            ],
        )
        for t in ("raw_lu", "raw_bl", "raw_ad"):
            self.given_table(t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])
        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"}, "raw_div", {}, None, out_t)

        self.assert_survives("tmp_ov_flt_poi", "valid")
        self.assert_eliminated("tmp_ov_flt_poi", "bad")
        self.assert_survives("tmp_ov_flt_poi", "rescued_med_055")
        self.assert_eliminated("tmp_ov_flt_poi", "low_conf_retail_055")
        assert self.db.execute("SELECT misc.category FROM tmp_ov_flt_poi WHERE id = 'valid'").fetchone() == ("italian_restaurant",)
