# tests/reg/filtering/test_REG_FLT_GEO_01_building_area.py

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltGeo01BuildingArea(BaseGeoETLTest):
    """[REG-FLT-GEO-01] & [REG-FLT-SEM-01] Building Area Pruning & Bi-level Subtype/Class Filtering."""

    def test_REG_FLT_GEO_01_building_area(self) -> None:
        rows = [
            {
                "id": "'large_valid'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))'))",
                "theme": "'buildings'", "type": "'building'", "version": "1",
                "misc": "{'subtype': 'residential', 'class': 'house', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'small_dropped'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))'))",
                "theme": "'buildings'", "type": "'building'", "version": "1",
                "misc": "{'subtype': 'residential', 'class': 'house', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_bld", rows=rows, resolutions=[8], include_siblings=False)

        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "mock_bld", "out_bld", "buildings", "building",
            categories_filter=["residential"], confidence_threshold=0.0, building_min_area_m2=20.0,
        )

        self.assert_survives("out_bld", "large_valid")
        self.assert_eliminated("out_bld", "small_dropped")

        preserved_class = self.db.execute("SELECT misc.class FROM out_bld WHERE id = 'large_valid'").fetchone()
        assert preserved_class == ("house",)