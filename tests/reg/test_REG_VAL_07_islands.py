# tests/reg/test_REG_VAL_07_islands.py
# VERSION ID: 06

from typing import List
from unittest.mock import patch
import pytest

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from tests.base_test import BaseValhallaTest


class TestRegVal07Islands(BaseValhallaTest):
    """
    [REG-VAL-07] Topological Island Detection.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @pytest.mark.parametrize(
        "coords, expected_island, table_suffix",
        [
            (
                [[[4.3400, 50.8000], [4.3401, 50.8000], [4.3401, 50.8001], [4.3400, 50.8001], [4.3400, 50.8000]]],
                True,
                "tiny"
            ),
            (
                [[[4.34, 50.80], [4.35, 50.80], [4.35, 50.81], [4.34, 50.81], [4.34, 50.80]]],
                False,
                "large"
            )
        ]
    )
    def test_REG_VAL_07_island_detection(
        self,
        coords: List[List[List[float]]],
        expected_island: bool,
        table_suffix: str
    ) -> None:
        """
        [REG-VAL-07] Validates heuristic topological island detection (is_island flag)
        for both degenerate micro-polygons (True) and normal network polygons (False).
        """
        self.config["alias_25__build_isochrones.island_area_ratio_thresholds"] = {"auto": 0.005}

        with patch("requests.Session.post") as mock_post:
            table_name = self.given_origins_and_mock_api(
                mock_post,
                coords=coords,
                table_name=f"mock_origins_{table_suffix}"
            )

            processor = ValhallaRoutingProcessor(self.db, config=self.config)
            out_table = f"out_iso_{table_suffix}"
            processor.process_isochrones(
                table_name,
                out_table,
                {"mode": "auto", "contour": 5, "origin_res": 10, "target_res": 10}
            )

            res = self.db.execute(f"SELECT is_island FROM {out_table} LIMIT 1").fetchone()
            assert res is not None, "Output table is empty."
            assert res[0] is expected_island, (
                f"[REG-VAL-07] Island Detection Violation: Expected is_island={expected_island}, got {res[0]}."
            )
            processor.cleanup()