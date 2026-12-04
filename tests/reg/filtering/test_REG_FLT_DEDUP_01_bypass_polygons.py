# tests/reg/filtering/test_REG_FLT_DEDUP_01_bypass_polygons.py

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup01BypassPolygons(BaseGeoETLTest):
    """[REG-FLT-DEDUP-01] Validates that non-point geometries bypass GROUP BY clustering."""

    def test_REG_FLT_DEDUP_01_bypass_polygons(self) -> None:
        rows = [
            {
                "id": "'bld-alpha'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
                "theme": "'buildings'", "type": "'building'",
                "misc": "{'class': 'residential', 'confidence': 0.9}",
            },
            {
                "id": "'bld-beta'",
                "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))'))",
                "theme": "'buildings'", "type": "'building'",
                "misc": "{'class': 'residential', 'confidence': 0.9}",
            },
        ]
        self.given_master_table("mock_stack_poly", rows=rows, resolutions=[8], include_siblings=False)

        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "mock_stack_poly", "out_dedup_poly", "buildings", "building", ["*"], 0.0, building_min_area_m2=0.0
        )
        self.assert_count("out_dedup_poly", 2)
        out_rows = self.db.execute(
            "SELECT id, siblings_ids, ST_GeometryType(geometry), ST_IsValid(geometry) FROM out_dedup_poly"
        ).fetchall()
        assert {r[0] for r in out_rows} == {"bld-alpha", "bld-beta"}
        assert all(r[1] == [] and r[2] == "MULTIPOLYGON" and bool(r[3]) for r in out_rows)