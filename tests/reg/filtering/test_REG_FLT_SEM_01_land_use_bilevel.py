# tests/reg/filtering/test_REG_FLT_SEM_01_land_use_bilevel.py

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01LandUseBilevel(BaseGeoETLTest):
    """[REG-FLT-SEM-01] Validates that base_land_use filters on subtype via filter_entity_store_cfg.csv and retains class."""

    def test_REG_FLT_SEM_01_land_use_bilevel_subtype_filtering(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        to_wgs = lambda w: f"ST_Transform(ST_GeomFromText('{w}'), 'EPSG:3035', 'OGC:CRS84', true)"
        self.given_table("raw_rd", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"}, [{"id": "'r1'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924040 3093000)"), "names": "{'primary': 'Rue A'}", "class": "'residential'", "subclass": "'street'"}])
        self.given_table(
            "raw_lu", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"},
            rows=[
                {"id": "'lu_park'", "geometry": to_wgs("POLYGON((3924000 3093005, 3924000 3093045, 3924040 3093045, 3924040 3093005, 3924000 3093005))"), "names": "{'primary': 'Parc Central'}", "subtype": "'park'", "class": "'garden'"},
                {"id": "'lu_agriculture'", "geometry": to_wgs("POLYGON((3924000 3093050, 3924000 3093090, 3924040 3093090, 3924040 3093050, 3924000 3093050))"), "names": "{'primary': 'Champ'}", "subtype": "'agriculture'", "class": "'farmland'"},
            ],
        )
        for t in ("raw_bl", "raw_ad", "raw_pl"):
            self.given_table(t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])
        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"}, "raw_div", {}, None, out_t)
        self.assert_survives("tmp_ov_flt_lu", "lu_park")
        self.assert_eliminated("tmp_ov_flt_lu", "lu_agriculture")
        assert self.db.execute("SELECT misc.subtype, misc.class FROM tmp_ov_flt_lu WHERE id = 'lu_park'").fetchone() == ("park", "garden")
