# tests/reg/test_REG_VAL_03_smoothing.py
# VERSION ID: 07

from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest


class TestRegVal03Smoothing(BaseValhallaTest):
    """
    [REG-VAL-03] Dynamic smoothing.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_03_smoothing_profiles(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-03] Ensures costing and contour bounds inject the correct generalization parameters.
        """
        table_name = self.given_origins_and_mock_api(mock_post)
        self.config["alias_25__build_isochrones.isochrone_smoothing_profiles"] = {
            "auto": {15: {"denoise": 0.8, "generalize": 500.0}}
        }

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            table_name,
            "out_smooth",
            {"mode": "auto", "contour": 15, "origin_res": 10, "target_res": 10}
        )

        call_args = mock_post.call_args[1]["json"]
        assert call_args["denoise"] == 0.8, "[REG-VAL-03] Smoothing Profile Violation."
        assert call_args["generalize"] == 500.0, "[REG-VAL-03] Smoothing Profile Violation."
        processor.cleanup()