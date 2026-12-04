# tests/reg/topology_and_wkb/mixin_topology.py

from typing import Any, Dict, List

from tests.base_test import BaseGeoETLTest


class TopologySuiteMixin(BaseGeoETLTest):
    """[REG-GEO-04] Shared helper for Street-to-Building Topology and WKB H3 Indexing tests."""

    @staticmethod
    def h3_cells_expr_from_3035(geom_expr: str, res: int = 9) -> str:
        return f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_Transform({geom_expr}, 'EPSG:3035', 'OGC:CRS84', true)), {res})::BIGINT[]"

    def given_topo_roads_and_blds(
        self,
        road_rows: List[Dict[str, Any]],
        bld_rows: List[Dict[str, Any]],
        road_table: str = "mock_road",
        bld_table: str = "mock_bld",
    ) -> None:
        self.given_master_table(road_table, rows=road_rows, resolutions=[9], include_siblings=True, metric_crs="EPSG:3035")
        self.given_master_table(bld_table, rows=bld_rows, resolutions=[9], include_siblings=True, metric_crs="EPSG:3035")