# tests/global_arc/scale_up/test_GLOBAL_ARC_44_zero_ram_virtual_view.py
# VERSION ID: 01

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc44ZeroRamVirtualView(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-44] Zero-RAM Reduce via Virtual VIEW across all declared Map-Reduce stages."""

    def test_GLOBAL_ARC_44_zero_ram_reduce_view(self) -> None:
        arc_44_stages = self.get_spec_perimeters("GLOBAL-ARC-44")
        target_files = [Path("core/base_processor.py")] + [Path(f"core/logic_{s}.py") for s in arc_44_stages]
        forbidden_sql_regex = "CREA" + "TE" + r"\s+" + "TA" + "BLE" + r"\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet"
        expected_sql_regex = r"CREATE\s+(OR\s+REPLACE\s+TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT"

        for logic_file in target_files:
            assert logic_file.exists(), f"Missing {logic_file}"
            content = logic_file.read_text(encoding="utf-8")
            if re.search(forbidden_sql_regex, content, re.IGNORECASE):
                pytest.fail(f"[GLOBAL-ARC-44] Found materialized table from read_parquet in {logic_file.name}.")
            has_direct_view = re.search(expected_sql_regex, content, re.IGNORECASE) is not None
            has_delegated_view = "self.create_chunks_view(" in content
            assert has_direct_view or has_delegated_view, (
                f"[GLOBAL-ARC-44] {logic_file.name} must implement or invoke a virtual VIEW for chunk assembly."
            )