# tests/reg/filtering/test_REG_FLT_DEDUP_02_semantic_keys.py

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup02SemanticKeys(BaseGeoETLTest):
    """
    [REG-FLT-DEDUP-02] Validates OVERTURE Stage 50 bilingual BE BRU address splitting vs FR preservation,
    BOSA unit cardinality (distinct units on same house_number -> n_units=2, n_house_numbers=1),
    and DE NULL postcode / NL postcode survival.
    """

    def test_REG_FLT_DEDUP_02_poi_semantic_merge_and_bosa_unit_preservation(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        to_wgs = lambda w: f"ST_Transform(ST_GeomFromText('{w}'), 'EPSG:3035', 'OGC:CRS84', true)"
        self.given_table("raw_rd", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"}, [{"id": "'r1'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924080 3093000)"), "names": "{'primary': 'Rue Haute - Hoogstraat'}", "class": "'residential'", "subclass": "'street'"}])
        self.given_table("raw_bl", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"}, [{"id": "'b1'", "geometry": to_wgs("POLYGON((3924005 3093002, 3924005 3093018, 3924025 3093018, 3924025 3093002, 3924005 3093002))"), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'apartments'"}])
        self.given_table(
            "raw_ad",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR", "address_levels": "STRUCT(value VARCHAR)[]"},
            rows=[
                {"id": "'s0_be_1'", "geometry": to_wgs("POINT(3924012 3093010)"), "street": "'Rue Haute - Hoogstraat'", "number": "'120'", "unit": "'0101'", "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]"},
                {"id": "'s0_be_2'", "geometry": to_wgs("POINT(3924012 3093010)"), "street": "'Rue Haute - Hoogstraat'", "number": "'120'", "unit": "'0201'", "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]"},
                {"id": "'s0_fr'", "geometry": to_wgs("POINT(3924055 3093005)"), "street": "'Rue Jean - Jacques'", "number": "'2'", "unit": "NULL", "postcode": "'59000'", "country": "'FR'", "address_levels": "[{'value': 'Lille'}]"},
                {"id": "'s0_nl'", "geometry": to_wgs("POINT(3924065 3093005)"), "street": "'Markt'", "number": "'3'", "unit": "'a'", "postcode": "'6211 AA'", "country": "'NL'", "address_levels": "[{'value': 'Maastricht'}]"},
                {"id": "'s0_de'", "geometry": to_wgs("POINT(3924075 3093005)"), "street": "'Hauptstraße'", "number": "'4'", "unit": "NULL", "postcode": "NULL", "country": "'DE'", "address_levels": "[{'value': 'NW'}]"},
            ],
        )
        for t in ("raw_lu", "raw_pl"):
            self.given_table(t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])
        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"}, "raw_div", {}, None, out_t)

        norm_addr = {
            str(r[0]): (r[1], r[2], r[3])
            for r in self.db.execute("SELECT id, misc.street_fr, misc.street_nl, misc.postcode FROM tmp_ov_flt_addr").fetchall()
        }
        assert norm_addr["s0_be_1"] == ("Rue Haute", "Hoogstraat", "1180")
        assert norm_addr["s0_fr"] == ("Rue Jean - Jacques", "Rue Jean - Jacques", "59000")
        assert norm_addr["s0_nl"] == ("Markt", "Markt", "6211 AA")
        assert norm_addr["s0_de"] == ("Hauptstraße", "Hauptstraße", None)
        assert self.db.execute("SELECT n_addrs, n_units FROM ov_b3d WHERE entity_id = 'b1'").fetchone() == (2, 2)
        assert self.db.execute("SELECT COUNT(*) FROM ov_feat WHERE entity_role = 'ADDRESS' AND house_number = '120'").fetchone() == (1,)
