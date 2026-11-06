# tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py
# VERSION ID: 02

from pathlib import Path

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc45NoUnnestIsochrones(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-45] Strict Flat Relational Schema & Zero UNNEST on res12_tt_edges and Wide Res 12."""

    def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline(self) -> None:
        checked_files = [
            Path("core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql"),
            Path("core/logic_compute_tt_matrix_res12.py"),
            Path("core/logic_build_wide_feature_table_res12.py"),
        ]
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath, strip_sql_comments=True)
            assert "unnest(" not in clean_content.lower(), (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.name}."
            )
