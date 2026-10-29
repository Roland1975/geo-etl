# tests/reg/valhalla/test_REG_VAL_02_reprojection.py
# VERSION ID: 11

from unittest.mock import MagicMock, patch

from core.logic_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal02Reprojection(ValhallaSuiteMixin, BaseValhallaTest):
    """
    [REG-VAL-02] Isochrone Reprojection.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from ValhallaSuiteMixin and BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_02_reprojection(self, mock_post: MagicMock) -> None:
        table_name = self.given_origins_and_mock_api(mock_post)

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            table_name,
            "out_iso",
            {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10},
        )

        res = self.db.execute("SELECT ST_XMin(geom_valhalla::GEOMETRY) FROM out_iso").fetchone()
        xmin = float(res[0]) if res and res[0] is not None else 0.0
        assert xmin > 600000
        processor.cleanup()