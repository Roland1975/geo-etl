# tests/reg/test_REG_VAL_04_adaptative.py
# VERSION ID: 10

from unittest.mock import patch, MagicMock

from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.logic_26_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_27_smooth_isochrones import IsochroneSmoothingProcessor
from tests.base_test import BaseValhallaTest


class TestRegVal04Adaptative(BaseValhallaTest):
    """
    [REG-VAL-04] & [GLOBAL-ARC-47] Strict Res 10 Schema across the 3-Way Isochrone Scission.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseValhallaTest.
    """

    @patch("requests.Session.post")
    def test_REG_VAL_04_strict_res10_scission_schemas(self, mock_post: MagicMock) -> None:
        """
        [REG-VAL-04] & [GLOBAL-ARC-47] Validates that:
        - Alias 25 outputs strictly (origin_h3_res10, costing, contour, geom_valhalla, is_island).
        - Alias 26 outputs strictly (origin_h3_res10, costing, contour, isochrone_h3_cell, parent_h3_res9).
        - Alias 27 outputs strictly (origin_h3_res10, costing, contour, geom_h3_hull).
        """
        table_name = self.given_origins_and_mock_api(mock_post)
        profile = {"mode": "pedestrian", "contour": 5, "origin_res": 10, "target_res": 10}

        # 1. Alias 25: Raw WKB Extraction
        proc_25 = ValhallaRoutingProcessor(self.db, config=self.config)
        proc_25.process_isochrones(
            source_expression=table_name,
            output_table_name="out_iso_25",
            profile=profile
        )
        cols_25 = [r[0] for r in self.db.execute("DESCRIBE out_iso_25").fetchall()]
        assert cols_25 == ["origin_h3_res10", "costing", "contour", "geom_valhalla", "is_island"]

        raw_pq = self.tmp_path / "raw_25.parquet"
        self.db.sql("FROM out_iso_25").write_parquet(raw_pq.as_posix())

        # 2. Alias 26: Flat H3 Polyfill
        proc_26 = IsochronePolyfillProcessor(self.db, config=self.config)
        proc_26.process_polyfill(
            raw_iso_expr=f"read_parquet('{raw_pq.as_posix()}')",
            output_table_name="out_iso_26",
            target_res=10
        )
        cols_26 = [r[0] for r in self.db.execute("DESCRIBE out_iso_26").fetchall()]
        assert cols_26 == ["origin_h3_res10", "costing", "contour", "isochrone_h3_cell", "parent_h3_res9"]

        flat_pq = self.tmp_path / "flat_26.parquet"
        self.db.sql("FROM out_iso_26").write_parquet(flat_pq.as_posix())

        # 3. Alias 27: Adaptive Hull Smoothing
        proc_27 = IsochroneSmoothingProcessor(self.db, config=self.config)
        proc_27.process_smoothing(
            flat_h3_expr=f"read_parquet('{flat_pq.as_posix()}')",
            output_table_name="out_iso_27",
            profile=profile
        )
        cols_27 = [r[0] for r in self.db.execute("DESCRIBE out_iso_27").fetchall()]
        assert cols_27 == ["origin_h3_res10", "costing", "contour", "geom_h3_hull"]

        proc_25.cleanup()
        proc_26.cleanup()
        proc_27.cleanup()