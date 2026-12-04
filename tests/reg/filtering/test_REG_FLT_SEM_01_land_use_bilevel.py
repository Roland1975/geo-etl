# tests/reg/filtering/test_REG_FLT_SEM_01_land_use_bilevel.py

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01LandUseBilevel(BaseGeoETLTest):
    """[REG-FLT-SEM-01] Validates that base_land_use filters on misc.subtype and retains misc.class."""

    def test_REG_FLT_SEM_01_land_use_bilevel_subtype_filtering(self) -> None:
        rows = [
            {
                "id": "'lu_commercial'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
                "theme": "'base'", "type": "'land_use'", "version": "1",
                "misc": "{'subtype': 'developed', 'class': 'commercial', 'confidence': 0.95}",
                "h3_res10": "[123]::BIGINT[]",
            },
            {
                "id": "'lu_agriculture'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
                "theme": "'base'", "type": "'land_use'", "version": "1",
                "misc": "{'subtype': 'agriculture', 'class': 'farmland', 'confidence': 0.95}",
                "h3_res10": "[123]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_lu", rows=rows, resolutions=[10], include_siblings=False)

        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "mock_lu", "out_lu", "base", "land_use",
            categories_filter=["developed", "residential"], confidence_threshold=0.70,
        )

        self.assert_survives("out_lu", "lu_commercial")
        self.assert_eliminated("out_lu", "lu_agriculture")

        lu_row = self.db.execute("SELECT misc.subtype, misc.class FROM out_lu WHERE id = 'lu_commercial'").fetchone()
        assert lu_row == ("developed", "commercial")