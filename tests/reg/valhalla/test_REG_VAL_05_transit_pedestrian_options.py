# tests/reg/valhalla/test_REG_VAL_05_transit_pedestrian_options.py
# VERSION ID: 01

from unittest.mock import MagicMock, patch

from core.logic_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal05TransitPedestrianOptions(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-05] Validates that pedestrian approach options route into costing_options.pedestrian in transit mode[cite: 1]."""

    @patch("requests.Session.post")
    def test_REG_VAL_05_transit_pedestrian_costing_options_routing(self, mock_post: MagicMock) -> None:
        table_name = self.given_origins_and_mock_api(mock_post)

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            source_expression=table_name,
            output_table_name="out_iso_transit",
            profile={
                "mode": "transit",
                "contour": 15,
                "origin_res": 9,
                "target_res": 9,
                "walking_speed": 4.8,
                "step_penalty": 30,
            },
        )

        assert mock_post.call_count == 1
        payload = mock_post.call_args[1]["json"]
        assert payload["costing"] == "transit"
        assert payload["costing_options"]["pedestrian"].get("walking_speed") == 4.8
        assert payload["costing_options"]["pedestrian"].get("step_penalty") == 30
        assert "walking_speed" not in payload["costing_options"].get("transit", {})
        processor.cleanup()