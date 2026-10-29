# tests/reg/valhalla/test_REG_VAL_05_exact_centroids.py
# VERSION ID: 01

from unittest.mock import MagicMock, patch
import h3

from core.logic_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal05ExactCentroids(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-05] Validates that Valhalla API receives exact H3 Res 12 anchor coordinates and speed_factor[cite: 1]."""

    @patch("requests.Session.post")
    def test_REG_VAL_05_parametric_exact_centroids(self, mock_post: MagicMock) -> None:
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
            profile={"mode": "auto", "contour": 10, "origin_res": 9, "target_res": 9, "speed_factor": 1.2},
        )

        assert mock_post.call_count == 1
        payload = mock_post.call_args[1]["json"]
        req_lat, req_lon = payload["locations"][0]["lat"], payload["locations"][0]["lon"]

        assert payload["costing_options"]["auto"].get("speed_factor") == 1.2
        h3_center_lat, h3_center_lon = (
            h3.cell_to_latlng(cell_hex)
            if hasattr(h3, "cell_to_latlng")
            else h3.h3_to_geo(cell_hex)
        )
        assert round(req_lon, 5) == round(h3_center_lon, 5)
        assert round(req_lat, 5) == round(h3_center_lat, 5)
        processor.cleanup()