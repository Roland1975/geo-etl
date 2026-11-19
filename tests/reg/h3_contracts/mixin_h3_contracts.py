# tests/reg/h3_contracts/mixin_h3_contracts.py
# VERSION ID: 02

from typing import Tuple
import h3
import shapely.geometry
import shapely.wkb

from tests.base_test import BaseGeoETLTest


class H3ContractsSuiteMixin(BaseGeoETLTest):
    """[REG-H3-OVL-01], [REG-H3-SCH-01], [REG-H3-SCH-03] & [GLOBAL-ARC-28] Shared helpers for H3 polyfill and contract tests[cite: 1]."""

    @staticmethod
    def make_thin_border_polygon_wkb(ref_lat: float = 50.8, ref_lng: float = 4.3, res: int = 9) -> Tuple[int, bytes]:
        cell_hex = (
            h3.latlng_to_cell(ref_lat, ref_lng, res)
            if hasattr(h3, "latlng_to_cell")
            else h3.geo_to_h3(ref_lat, ref_lng, res)
        )
        cell_int = int(cell_hex, 16)
        boundary = (
            h3.cell_to_boundary(cell_hex)
            if hasattr(h3, "cell_to_boundary")
            else h3.h3_to_geo_boundary(cell_hex)
        )
        pt1, pt2 = boundary[0], boundary[1]
        line = shapely.geometry.LineString([(pt1[1], pt1[0]), (pt2[1], pt2[0])])
        return cell_int, shapely.wkb.dumps(line.buffer(0.0001))