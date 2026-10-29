# tests/reg/valhalla/test_REG_VAL_04_scission_schemas.py
# VERSION ID: 01

from unittest.mock import MagicMock, patch

from core.logic_build_isochrones import ValhallaRoutingProcessor
from core.logic_polyfill_isochrones import IsochronePolyfillProcessor
from core.logic_smooth_isochrones import IsochroneSmoothingProcessor
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal04ScissionSchemas(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-04] & [GLOBAL-ARC-47] Validates the 3-way isochrone scission schemas[cite: 1]."""

    @patch("requests.Session.post")
    def test_REG_VAL_04_strict_scission_schemas(self, mock_post: MagicMock) -> None:
        table_name = self.given_origins_and_mock_api(mock_post)
        profile = {"mode": "pedestrian", "contour": 5, "origin_res": 9, "target_res": 9}

        proc_raw = ValhallaRoutingProcessor(self.db, config=self.config)
        proc_raw.process_isochrones(table_name, "out_iso_raw", profile)
        cols_raw = [r[0] for r in self.db.execute("DESCRIBE out_iso_raw").fetchall()]
        assert cols_raw == ["origin_h3_cell", "costing", "contour", "geom_valhalla", "is_island"]

        raw_pq = self.tmp_path / "raw_iso.parquet"
        self.db.sql("FROM out_iso_raw").write_parquet(raw_pq.as_posix())

        proc_polyfill = IsochronePolyfillProcessor(self.db, config=self.config)
        proc_polyfill.process_polyfill(f"read_parquet('{raw_pq.as_posix()}')", "out_iso_polyfill", target_res=9)
        cols_polyfill = [r[0] for r in self.db.execute("DESCRIBE out_iso_polyfill").fetchall()]
        assert cols_polyfill == ["origin_h3_cell", "costing", "contour", "isochrone_h3_cell", "parent_h3_cell"]

        flat_pq = self.tmp_path / "flat_iso.parquet"
        self.db.sql("FROM out_iso_polyfill").write_parquet(flat_pq.as_posix())

        proc_smooth = IsochroneSmoothingProcessor(self.db, config=self.config)
        proc_smooth.process_smoothing(f"read_parquet('{flat_pq.as_posix()}')", "out_iso_smooth", profile)
        cols_smooth = [r[0] for r in self.db.execute("DESCRIBE out_iso_smooth").fetchall()]
        assert cols_smooth == ["origin_h3_cell", "costing", "contour", "geom_h3_hull"]

        proc_raw.cleanup()
        proc_polyfill.cleanup()
        proc_smooth.cleanup()