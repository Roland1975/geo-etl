# tests/reg/test_REG_VAL_02_reprojection.py
# VERSION ID: 09

from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest


class TestRegVal02Reprojection(BaseValhallaTest):
    """
    [REG-VAL-02] Isochrone Reprojection.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_02_reprojection(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-02] Ensures Valhalla WGS84 outputs are forcibly reprojected
        to EPSG:3812 on the geom_valhalla field.
        """
        table_name = self.given_origins_and_mock_api(mock_post)

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            table_name,
            "out_iso",
            {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10}
        )

        res = self.db.execute("SELECT ST_XMin(geom_valhalla::GEOMETRY) FROM out_iso").fetchone()
        xmin = float(res[0]) if res and res[0] is not None else 0.0

        assert xmin > 600000, (
            "[REG-VAL-02] Reprojection Failure: Valhalla output was not successfully transformed to EPSG:3812."
        )
        processor.cleanup()