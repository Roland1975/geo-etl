# tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py

from pathlib import Path
from typing import List

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc45NoUnnestIsochrones(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-45] Strict 1NF Flat Relational Schema & Zero UNNEST/STRUCT_PACK across all declared perimeters."""

    def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline(self) -> None:
        checked_files: List[Path] = []
        for sid in self.get_spec_perimeters("GLOBAL-ARC-45"):
            logic_p = Path(f"core/logic_{sid}.py")
            if logic_p.exists():
                checked_files.append(logic_p)
            for sub_dir, glob_pat in ((Path(f"core/mixins/{sid}"), "*.py"), (Path(f"core/sql/{sid}"), "*.sql")):
                if sub_dir.exists():
                    checked_files.extend(p for p in sorted(sub_dir.glob(glob_pat)) if p.name != "__init__.py")
        checked_files.append(Path("tools/build_valhalla_isochrones.py"))
        iso_mixins = Path("tools/mixins/build_valhalla_isochrones")
        if iso_mixins.exists():
            checked_files.extend(p for p in sorted(iso_mixins.glob("*.py")) if p.name != "__init__.py")

        assert len(checked_files) >= 50, f"[GLOBAL-ARC-45] Expected >= 50 checked files, got {len(checked_files)}"
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath, strip_sql_comments=True).lower()
            assert "unnest(" not in clean_content, (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.as_posix()}."
            )
            assert "struct_pack(" not in clean_content, (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'struct_pack' found in {fpath.as_posix()}."
            )
