# tests/reg/topology_and_wkb/test_REG_GEO_02_flat_cap_and_parent_merge.py
# VERSION ID: 01

from core.logic_topology_face_to_face import TopologyProcessor
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo02FlatCapAndParentMerge(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-02] Validates parent road ST_LineMerge reconstitution and flat-cap lateral ray-casting."""

    def test_REG_GEO_02_flat_cap_no_longitudinal_overshoot_and_parent_merge(self) -> None:
        processor = TopologyProcessor(self.db)
        rows_road = [
            {
                "id": "'road_main_891fa44f413ffff_1'",
                "geometry": "ST_GeomFromText('LINESTRING(649000 665000, 649000 665025)')",
                "misc": "{'class': 'residential'}",
            },
            {
                "id": "'road_main_891fa44f417ffff_1'",
                "geometry": "ST_GeomFromText('LINESTRING(649000 665025, 649000 665050)')",
                "misc": "{'class': 'residential'}",
            },
        ]
        geom_lat = "ST_GeomFromText('POLYGON((649008 665020, 649008 665030, 649012 665030, 649012 665020, 649008 665020))')"
        geom_lon = "ST_GeomFromText('POLYGON((648998 665058, 648998 665062, 649002 665062, 649002 665058, 648998 665058))')"
        rows_bld = [
            {"id": "'bld_lateral'", "geometry": geom_lat, "h3_res9": self.h3_cells_expr_from_3812(geom_lat, 9)},
            {"id": "'bld_longitudinal'", "geometry": geom_lon, "h3_res9": self.h3_cells_expr_from_3812(geom_lon, 9)},
        ]
        self.given_topo_roads_and_blds(rows_road, rows_bld, road_table="mock_split_road", bld_table="mock_cap_blds")

        try:
            processor.process_face_to_face(
                "mock_split_road", "mock_cap_blds", "out_cap_a", "out_cap_b",
                {"residential": {"distances": [10.0], "active_passes": [1], "seg": 5.0}},
            )
            res = {r[0]: r[1] for r in self.db.execute("SELECT building_id, facing_segments FROM out_cap_b").fetchall()}
            assert "bld_lateral" in res and res["bld_lateral"][0]["segment_id"] == "road_main"
            assert "bld_longitudinal" not in res
        finally:
            processor.cleanup()