# tests/reg/filtering/test_REG_FLT_GEO_01_building_area.py

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegFltGeo01BuildingArea(BaseGeoETLTest):
    """[REG-FLT-GEO-01] & [REG-FLT-SEM-01] Building Area Measurement & Bi-level Subtype/Class Filtering."""

    def test_REG_FLT_GEO_01_building_area(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        to_wgs = lambda w: f"ST_Transform(ST_GeomFromText('{w}'), 'EPSG:3035', 'OGC:CRS84', true)"
        self.given_table("raw_rd", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"}, [{"id": "'r1'", "geometry": to_wgs("LINESTRING(3924000 3093000, 3924040 3093000)"), "names": "{'primary': 'Rue A'}", "class": "'residential'", "subclass": "'street'"}])
        self.given_table(
            "raw_bl", {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"},
            rows=[
                {"id": "'large_valid'", "geometry": to_wgs("POLYGON((3924000 3093005, 3924000 3093025, 3924020 3093025, 3924020 3093005, 3924000 3093005))"), "names": "{'primary': ''}", "subtype": "'residential'", "class": "'house'"},
                {"id": "'disallowed_sub'", "geometry": to_wgs("POLYGON((3924025 3093005, 3924025 3093015, 3924035 3093015, 3924035 3093005, 3924025 3093005))"), "names": "{'primary': ''}", "subtype": "'military_bunker_fake'", "class": "'bunker'"},
            ],
        )
        for t in ("raw_lu", "raw_ad", "raw_pl"):
            self.given_table(t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])
        self.given_table("raw_div", ParquetContractValidator.get_overture_division_bridge_contract(), [])
        out_t = {"ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag", "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div", "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat", "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis"}
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology({"transportation_segment": "raw_rd", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"}, "raw_div", {}, None, out_t)
        row = self.db.execute("SELECT entity_id, primary_cat, secondary_cat, area_2d_m2 FROM ov_b3d").fetchall()
        assert len(row) == 1 and row[0][:3] == ("large_valid", "residential", "house") and abs(float(row[0][3]) - 400.0) < 2.0
