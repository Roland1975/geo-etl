# tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py
# VERSION ID: 01

from pathlib import Path

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc45NoUnnestIsochrones(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-45] Strict Flat Relational Schema & Zero UNNEST on Isochrone pipeline."""

    def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline(self) -> None:
        checked_files = [
            Path("core/sql/build_isochrones_routing.sql"),
            Path("core/logic_build_isochrones.py"),
            Path("core/logic_polyfill_isochrones.py"),
            Path("core/logic_smooth_isochrones.py"),
        ]
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath, strip_sql_comments=True)
            assert "unnest(" not in clean_content.lower(), (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.name}."
            )