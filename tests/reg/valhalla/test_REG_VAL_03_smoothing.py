# tests/reg/valhalla/test_REG_VAL_03_smoothing.py
# VERSION ID: 09

from unittest.mock import MagicMock, patch

from core.logic_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal03Smoothing(ValhallaSuiteMixin, BaseValhallaTest):
    """
    [REG-VAL-03] Dynamic smoothing.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from ValhallaSuiteMixin and BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_03_smoothing_profiles(self, mock_post: MagicMock) -> None:
        table_name = self.given_origins_and_mock_api(mock_post)
        self.config["build_isochrones.isochrone_smoothing_profiles"] = {
            "auto": {15: {"denoise": 0.8, "generalize": 500.0}}
        }

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            table_name,
            "out_smooth",
            {"mode": "auto", "contour": 15, "origin_res": 10, "target_res": 10},
        )

        call_args = mock_post.call_args[1]["json"]
        assert call_args["denoise"] == 0.8 and call_args["generalize"] == 500.0
        processor.cleanup()