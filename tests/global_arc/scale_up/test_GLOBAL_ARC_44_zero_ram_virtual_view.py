# tests/global_arc/scale_up/test_GLOBAL_ARC_44_zero_ram_virtual_view.py

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc44ZeroRamVirtualView(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW across all declared Map-Reduce stages."""

    def test_GLOBAL_ARC_44_zero_ram_reduce_view(self) -> None:
        arc_44_stages = self.get_spec_perimeters("GLOBAL-ARC-44")
        forbidden_sql_re = re.compile(
            "CREA" + "TE" + r"\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?"
            + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT[\s\S]{0,200}?FROM\s+read_parquet\([^)]*\*\.parquet",
            re.IGNORECASE,
        )
        expected_sql_re = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT", re.IGNORECASE)

        base_code = read_code_without_comments(Path("core/base_processor.py"), strip_sql_comments=True)
        assert not forbidden_sql_re.search(base_code)
        assert expected_sql_re.search(base_code)

        for sid in arc_44_stages:
            logic_file = Path(f"core/logic_{sid}.py")
            assert logic_file.exists(), f"Missing {logic_file}"
            stage_files = [logic_file]
            if Path(f"core/mixins/{sid}").exists():
                stage_files.extend(sorted(Path(f"core/mixins/{sid}").glob("*.py")))
            if Path(f"core/sql/{sid}").exists():
                stage_files.extend(sorted(Path(f"core/sql/{sid}").glob("*.sql")))
            combined = "\n".join(read_code_without_comments(p, strip_sql_comments=True) for p in stage_files)
            if forbidden_sql_re.search(combined):
                pytest.fail(f"[GLOBAL-ARC-44] Found materialized table from read_parquet(*.parquet) in stage '{sid}'.")
            if not (expected_sql_re.search(combined) or "self.create_chunks_view(" in combined):
                pytest.fail(f"[GLOBAL-ARC-44] Stage '{sid}' must implement or invoke a virtual VIEW for chunk assembly.")