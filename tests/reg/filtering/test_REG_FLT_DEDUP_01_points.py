# tests/reg/filtering/test_REG_FLT_DEDUP_01_points.py
# VERSION ID: 01

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup01Points(BaseGeoETLTest):
    """[REG-FLT-DEDUP-01] Validates that identical point features sharing H3 Res 15 cell merge into siblings_ids."""

    def test_REG_FLT_DEDUP_01_hybrid_anti_stacking_points(self) -> None:
        rows = [
            {
                "id": "'uuid-alpha'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'",
                "misc": "{'category': 'cafe', 'confidence': 0.9}",
            },
            {
                "id": "'uuid-beta'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'",
                "misc": "{'category': 'cafe', 'confidence': 0.9}",
            },
        ]
        self.given_master_table("mock_stack_pts", rows=rows, resolutions=[8], include_siblings=False)

        SemanticFilteringProcessor(self.db).process_feature(
            "mock_stack_pts", "out_dedup_pts", "places", "place", ["*"], 0.0
        )
        self.assert_count("out_dedup_pts", 1)

        master_row = self.db.execute("SELECT id, siblings_ids FROM out_dedup_pts").fetchone()
        assert master_row is not None and len(master_row[1]) == 1