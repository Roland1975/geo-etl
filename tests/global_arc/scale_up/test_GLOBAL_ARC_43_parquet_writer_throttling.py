# tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py
# VERSION ID: 03

from pathlib import Path
import re
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc43ParquetWriterThrottling(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-43] Verifies that 100% of Parquet COPY exports enforce ROW_GROUP_SIZE throttling."""

    def test_GLOBAL_ARC_43_parquet_writer_throttling(self) -> None:
        copy_format_re = re.compile(r"\(\s*FORMAT\s+PARQUET([^)]*)\)", re.IGNORECASE | re.DOTALL)
        prod_files = sorted(Path("core").rglob("*.py")) + sorted(Path("executors").rglob("*.py"))
        violations = []

        matched_copies = 0
        for py_file in prod_files:
            clean_code = read_code_without_comments(py_file, strip_sql_comments=True)
            for match in copy_format_re.finditer(clean_code):
                matched_copies += 1
                opts = match.group(1)
                if "ROW_GROUP_SIZE" not in opts.upper() and "{rg_clause}" not in opts:
                    line_no = clean_code[:match.start()].count("\n") + 1
                    violations.append(
                        f"{py_file.as_posix()}:{line_no}: Parquet COPY missing ROW_GROUP_SIZE -> ({match.group(0)})"
                    )

        assert matched_copies >= 10, "Expected at least 10 Parquet COPY blocks across core/ and executors/."

        for stage_id in self.get_spec_perimeters("GLOBAL-ARC-43"):
            exec_file, logic_file = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
            logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
            if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code:
                violations.append(f"{stage_id}: missing strict_row_group=True or ROW_GROUP_SIZE")

        if violations:
            pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))