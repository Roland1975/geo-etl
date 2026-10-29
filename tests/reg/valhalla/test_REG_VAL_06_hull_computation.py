# tests/reg/valhalla/test_REG_VAL_06_hull_computation.py
# VERSION ID: 01

import shapely.wkb

from core.udfs_spatial import adaptive_hull_wkb
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal06HullComputation(ValhallaSuiteMixin, BaseValhallaTest):
    """[GLOBAL-ARC-32] & [REG-VAL-06] Verifies Convex vs Concave hull computation and cell coverage on U-shapes[cite: 1]."""

    def test_REG_VAL_06_adaptive_hull_computation_and_coverage(self) -> None:
        u_shape, wkb_in = self.build_u_shape_multipolygon()

        convex_wkb = adaptive_hull_wkb(wkb_in, method="convex", ratio=0.0, tolerance=0.0)
        assert convex_wkb is not None
        geom_convex = shapely.wkb.loads(convex_wkb)

        concave_wkb = adaptive_hull_wkb(wkb_in, method="concave", ratio=0.05, tolerance=25.0)
        assert concave_wkb is not None
        geom_concave = shapely.wkb.loads(concave_wkb)

        assert geom_concave.area < geom_convex.area
        assert geom_concave.is_valid
        assert (geom_concave.intersection(u_shape).area / u_shape.area) > 0.99