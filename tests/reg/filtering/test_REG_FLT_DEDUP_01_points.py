# tests/reg/filtering/test_REG_FLT_DEDUP_01_points.py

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

        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "mock_stack_pts", "out_dedup_pts", "places", "place", ["*"], 0.0
        )
        self.assert_count("out_dedup_pts", 1)

        master_row = self.db.execute(
            "SELECT id, siblings_ids, ST_X(ST_Centroid(geometry)), ST_Y(ST_Centroid(geometry)) FROM out_dedup_pts"
        ).fetchone()
        assert master_row is not None and len(master_row[1]) == 1
        assert {master_row[0], master_row[1][0]} == {"uuid-alpha", "uuid-beta"}
        assert abs(float(master_row[2]) - 649000.0) < 1e-6 and abs(float(master_row[3]) - 665000.0) < 1e-6