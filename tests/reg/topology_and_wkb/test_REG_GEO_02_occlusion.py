# tests/reg/topology_and_wkb/test_REG_GEO_02_occlusion.py
# VERSION ID: 01

from core.logic_topology_face_to_face import TopologyProcessor
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo02Occlusion(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-02] Validates that Building A (closer) is captured at Pass 1 using lateral offset waves."""

    def test_REG_GEO_02_face_to_face_occlusion(self) -> None:
        processor = TopologyProcessor(self.db)
        rows_road = [
            {
                "id": "'road_1'",
                "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
                "misc": "{'class': 'residential'}",
            }
        ]
        geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649005 665021, 649005 665009, 649002 665009))')"
        rows_bld = [{"id": "'bld_a'", "geometry": geom_bld, "h3_res9": self.h3_cells_expr_from_3812(geom_bld, 9)}]
        self.given_topo_roads_and_blds(rows_road, rows_bld)

        road_params = {"residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0}}
        try:
            processor.process_face_to_face("mock_road", "mock_bld", "out_a", "out_b", road_params)
            res = self.db.execute("SELECT building_id, facing_segments FROM out_b").fetchall()
            bld_map = {r[0]: r[1] for r in res}
            assert "bld_a" in bld_map
            assert len(bld_map["bld_a"]) == 1 and bld_map["bld_a"][0]["distance_pass"] == 1
        finally:
            processor.cleanup()