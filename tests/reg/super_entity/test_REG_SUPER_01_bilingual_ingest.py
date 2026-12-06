# tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01BilingualIngest(SuperEntitySuiteMixin, BaseGeoETLTest):
    """[REG-SUPER-01] & [REG-FLT-SEM-01] Validation of OVERTURE v3 bilingual FR/NL splitting, has_name & sidewalk/crosswalk pruning."""

    def test_REG_SUPER_01_bilingual_ingest_and_bilevel_filter(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        self.given_table(
            "raw_rd",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"},
            rows=[
                {"id": "'fw_path'", "geometry": "ST_GeomFromText('LINESTRING(4.3500 50.8100, 4.3506 50.8100)')", "names": "{'primary': 'Rue de Stalle - Stallestraat'}", "class": "'residential'", "subclass": "NULL"},
                {"id": "'fw_sidewalk'", "geometry": "ST_GeomFromText('LINESTRING(4.3500 50.8101, 4.3506 50.8101)')", "names": "{'primary': 'Trottoir'}", "class": "'footway'", "subclass": "'sidewalk'"},
                {"id": "'fw_crosswalk'", "geometry": "ST_GeomFromText('LINESTRING(4.3500 50.8102, 4.3506 50.8102)')", "names": "{'primary': 'Passage'}", "class": "'footway'", "subclass": "'crosswalk'"},
            ],
        )
        self.given_table(
            "raw_pl",
            {
                "id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)",
                "taxonomy": "STRUCT(primary VARCHAR)", "basic_category": "VARCHAR",
                "operating_status": "VARCHAR", "confidence": "DOUBLE",
                "addresses": "STRUCT(freeform VARCHAR, postcode VARCHAR)[]",
            },
            rows=[
                {
                    "id": "'poi_pharma'", "geometry": "ST_GeomFromText('POINT(4.3503 50.8100)')",
                    "names": "{'primary': 'Pharmacie du Parc - Parkapotheek'}",
                    "taxonomy": "{'primary': 'pharmacy_and_drug_store'}", "basic_category": "'pharmacy'",
                    "operating_status": "'open'", "confidence": "0.95",
                    "addresses": "[{'freeform': '40 Rue de Stalle - Stallestraat', 'postcode': 'B-1180'}]",
                },
                {
                    "id": "'poi_closed'", "geometry": "ST_GeomFromText('POINT(4.3504 50.8100)')",
                    "names": "{'primary': 'Old Shop'}", "taxonomy": "{'primary': 'pharmacy'}",
                    "basic_category": "'pharmacy'", "operating_status": "'permanently_closed'",
                    "confidence": "0.95", "addresses": "[]",
                },
            ],
        )
        self.given_table("raw_lu", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"}, [])
        self.given_table("raw_bl", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"}, [])
        self.given_table(
            "raw_ad",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR", "address_levels": "STRUCT(value VARCHAR)[]"},
            rows=[{
                "id": "'addr_bru'", "geometry": "ST_GeomFromText('POINT(4.3503 50.8100)')",
                "street": "'Rue de Stalle - Stallestraat'", "number": "'40'", "unit": "''",
                "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]",
            }],
        )
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])

        proc = OvertureMorphologyStoreProcessor(self.db, config=self.config)
        out_tables = {
            "ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag",
            "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div",
            "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat",
            "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis",
        }
        proc.process_overture_morphology(
            {"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"},
            "raw_div", {}, None, out_tables,
        )

        poi_row = self.db.execute("SELECT has_name, misc.name_fr, misc.name_nl, misc.street_fr, misc.street_nl FROM tmp_ov_flt_poi WHERE id = 'poi_pharma'").fetchone()
        assert poi_row == (True, "Pharmacie du Parc", "Parkapotheek", "40 Rue de Stalle", "Stallestraat")
        assert self.db.execute("SELECT COUNT(*) FROM tmp_ov_flt_poi WHERE id = 'poi_closed'").fetchone() == (0,)
        addr_row = self.db.execute("SELECT misc.street_fr, misc.street_nl FROM tmp_ov_flt_addr WHERE id = 'addr_bru'").fetchone()
        assert addr_row == ("Rue de Stalle", "Stallestraat")
        topo_ids = {str(r[0]) for r in self.db.execute("SELECT DISTINCT segment_id FROM ov_topo").fetchall()}
        assert "fw_path" in topo_ids and "fw_sidewalk" not in topo_ids and "fw_crosswalk" not in topo_ids
