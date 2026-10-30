# tests/reg/topology_and_wkb/test_REG_GEO_02_corner_building.py
# VERSION ID: 02

from core.logic_topology_face_to_face import TopologyProcessor
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo02CornerBuilding(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-02] & [REG-GEO-04] Validates 1-N Corner Building logic, street_fr/nl & distance_m enrichment."""

    def test_REG_GEO_02_face_to_face_corner_building(self) -> None:
        processor = TopologyProcessor(self.db)
        rows_road = [
            {
                "id": "'08b12ae0-635e-49bc-a2d9-cf3b1dc97424_891fa44f413ffff_1'",
                "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665050)')",
                "misc": "{'class': 'residential', 'name': 'Rue A', 'name_fr': 'Rue A', 'name_nl': 'Straat A'}",
            },
            {
                "id": "'19c23bf1-746f-49bc-a2d9-cf3b1dc97425_891fa44f413ffff_1'",
                "geometry": "ST_GeomFromText('LINESTRING(648950 665025, 649050 665025)')",
                "misc": "{'class': 'primary', 'name': 'Avenue B', 'name_fr': 'Avenue B', 'name_nl': 'Laan B'}",
            },
        ]
        geom_bld = "ST_GeomFromText('POLYGON((649002 665009, 649002 665021, 649008 665021, 649008 665009, 649002 665009))')"
        rows_bld = [
            {
                "id": "'88e58876-84c3-4062-a479-e3b834307f7c_891fa44f413ffff_1'",
                "entity_id": "'88e58876-84c3-4062-a479-e3b834307f7c_891fa44f413ffff_1'",
                "geometry": geom_bld,
                "h3_res9": self.h3_cells_expr_from_3812(geom_bld, 9),
            }
        ]
        self.given_topo_roads_and_blds(rows_road, rows_bld)

        road_params = {
            "residential": {"distances": [3.0, 6.0, 9.0, 12.0], "active_passes": [1, 2], "seg": 5.0},
            "primary": {"distances": [3.0, 7.0, 11.0, 15.0], "active_passes": [1, 2], "seg": 5.0},
        }
        try:
            processor.process_face_to_face("mock_road", "mock_bld", "out_a", "out_b", road_params)
            res = self.db.execute("SELECT building_id, facing_segments FROM out_b").fetchall()
            assert len(res) == 1
            building_id, facing_segments = res[0]
            assert building_id == "88e58876-84c3-4062-a479-e3b834307f7c"
            assert len(facing_segments) == 2

            seg_dict = {s["segment_id"]: s for s in facing_segments}
            s1 = seg_dict["08b12ae0-635e-49bc-a2d9-cf3b1dc97424"]
            s2 = seg_dict["19c23bf1-746f-49bc-a2d9-cf3b1dc97425"]
            assert s1["distance_pass"] == 1 and s1["street_fr"] == "Rue A" and s1["distance_m"] == 2.0
            assert s2["distance_pass"] == 2 and s2["street_fr"] == "Avenue B" and s2["distance_m"] == 4.0
        finally:
            processor.cleanup()