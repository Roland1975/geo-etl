# tests/global_arc/scale_up/test_GLOBAL_ARC_41_50_z_order_range_partitioning.py
# VERSION ID: 01

from pathlib import Path

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc41And50ZOrderRangePartitioning(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-41] & [GLOBAL-ARC-50] Contiguous Z-Order range partitioning on origin_h3_cell."""

    def test_GLOBAL_ARC_41_50_contiguous_z_order_range_partitioning(self) -> None:
        for fpath in [Path("core/logic_smooth_isochrones.py"), Path("core/logic_compute_metrics.py")]:
            clean_content = read_code_without_comments(fpath)
            assert "origin_h3_cell >=" in clean_content and "origin_h3_cell <=" in clean_content, (
                f"[GLOBAL-ARC-50] {fpath.name} must filter batches using contiguous Z-Order range predicates."
            )
            assert "parent_h3_cell IN" not in clean_content, (
                f"[GLOBAL-ARC-41] {fpath.name} must not partition workers on target cell parent_h3_cell."
            )