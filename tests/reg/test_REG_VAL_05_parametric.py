# tests/reg/test_REG_VAL_05_parametric.py
# VERSION ID: 10

from unittest.mock import patch, MagicMock
import h3

from core.logic_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest


class TestRegVal05Parametric(BaseValhallaTest):
    """
    [REG-VAL-05] Parametric Routing Profiles & Network-Anchored Centroids.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_05_parametric_exact_centroids(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-05] Validates that the Valhalla API is hit with the exact H3 Res 12 anchor coordinates
        (`origin_anchor_h3_cell`) injected by the Origin Preparator.
        """
        cell_hex = (
            h3.latlng_to_cell(50.8, 4.34, 12)
            if hasattr(h3, "latlng_to_cell")
            else h3.geo_to_h3(50.8, 4.34, 12)
        )
        cell_int = int(cell_hex, 16)

        table_name = self.given_origins_and_mock_api(mock_post, anchor_cell=cell_int)

        processor = ValhallaRoutingProcessor(self.db, config=self.config)
        processor.process_isochrones(
            source_expression=table_name,
            output_table_name="out_iso",
            profile={"mode": "auto", "contour": 10, "origin_res": 9, "target_res": 9, "speed_factor": 1.2}
        )

        assert mock_post.call_count == 1, "Valhalla API was never called."
        payload = mock_post.call_args[1]["json"]
        req_lat = payload["locations"][0]["lat"]
        req_lon = payload["locations"][0]["lon"]

        assert "costing_options" in payload, "[REG-VAL-05] Payload violation: costing_options missing."
        assert payload["costing_options"]["auto"].get("speed_factor") == 1.2, (
            "[REG-VAL-05] Payload violation: speed_factor not dynamically injected."
        )

        h3_center_lat, h3_center_lon = (
            h3.cell_to_latlng(cell_hex)
            if hasattr(h3, "cell_to_latlng")
            else h3.h3_to_geo(cell_hex)
        )

        assert round(req_lon, 5) == round(h3_center_lon, 5), (
            "[REG-VAL-05] Origin Violation: Must be exact H3 Res 12 anchor center."
        )
        assert round(req_lat, 5) == round(h3_center_lat, 5), (
            "[REG-VAL-05] Origin Violation: Must be exact H3 Res 12 anchor center."
        )
        processor.cleanup()

    @patch("requests.Session.post")
    def test_REG_VAL_05_transit_pedestrian_costing_options_routing(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-05] Validates that in 'transit' mode, pedestrian approach options
        ('walking_speed', 'walkway_factor', 'max_hiking_difficulty', 'step_penalty')
        are injected into req_payload['costing_options']['pedestrian'] and NOT into
        req_payload['costing_options']['transit'].
        """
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
                "step_penalty": 30
            }
        )

        assert mock_post.call_count == 1, "Valhalla API was never called for transit profile."
        payload = mock_post.call_args[1]["json"]

        assert payload["costing"] == "transit"
        assert "costing_options" in payload, "[REG-VAL-05] costing_options missing from transit payload."
        assert "pedestrian" in payload["costing_options"], (
            "[REG-VAL-05] Pedestrian costing_options block missing when routing transit with walking_speed."
        )
        assert payload["costing_options"]["pedestrian"].get("walking_speed") == 4.8
        assert payload["costing_options"]["pedestrian"].get("step_penalty") == 30
        assert "walking_speed" not in payload["costing_options"].get("transit", {})
        processor.cleanup()