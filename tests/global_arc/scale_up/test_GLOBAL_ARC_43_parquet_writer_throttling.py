# tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py

import ast
from pathlib import Path
import re
from typing import List
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc43ParquetWriterThrottling(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-43] Verifies that 100% of Parquet COPY & pq.write_table exports enforce ZSTD and ROW_GROUP_SIZE throttling."""

    def test_GLOBAL_ARC_43_parquet_writer_throttling(self) -> None:
        copy_format_re = re.compile(r"\(([^()]*\bFORMAT\s+PARQUET[^()]*)\)", re.IGNORECASE | re.DOTALL)
        bad_copy = "COPY my_tbl TO 'x.parquet' (COMPRESSION 'ZSTD', FORMAT PARQUET)"
        bad_m = copy_format_re.search(bad_copy)
        assert bad_m is not None and "ROW_GROUP_SIZE" not in bad_m.group(1).upper()

        py_files = (
            sorted(Path("core").rglob("*.py"))
            + sorted(Path("executors").rglob("*.py"))
            + sorted(Path("tools").rglob("*.py"))
        )
        prod_files = py_files + sorted(Path("core/sql").rglob("*.sql"))
        violations: List[str] = []

        matched_copies = 0
        for src_file in prod_files:
            clean_code = read_code_without_comments(src_file, strip_sql_comments=True)
            for match in copy_format_re.finditer(clean_code):
                matched_copies += 1
                opts = match.group(1)
                opts_u = opts.upper()
                if ("ROW_GROUP_SIZE" not in opts_u and "{rg_clause}" not in opts) or "ZSTD" not in opts_u:
                    line_no = clean_code[:match.start()].count("\n") + 1
                    violations.append(
                        f"{src_file.as_posix()}:{line_no}: Parquet COPY missing ROW_GROUP_SIZE or ZSTD -> ({match.group(0)})"
                    )

        assert matched_copies >= 5, "Expected at least 5 Parquet COPY blocks across core/, executors/, tools/ and core/sql/."

        pq_rg_required = {"core/utils/execution/exec_batch_runner.py", "tools/build_valhalla_isochrones.py"}
        pq_writes = 0
        for py_file in py_files:
            rel = py_file.as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "write_table"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "pq"
                ):
                    pq_writes += 1
                    kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                    comp_val = kw_map.get("compression")
                    is_zstd = isinstance(comp_val, ast.Constant) and isinstance(comp_val.value, str) and comp_val.value.upper() == "ZSTD"
                    if not is_zstd:
                        violations.append(f"{rel}:{node.lineno}: pq.write_table() missing compression='ZSTD'")
                    if rel in pq_rg_required and "row_group_size" not in kw_map:
                        violations.append(f"{rel}:{node.lineno}: data writer pq.write_table() missing row_group_size=")
        assert pq_writes >= 6, f"[GLOBAL-ARC-43] Expected >= 6 pq.write_table() calls, got {pq_writes}"

        iso_exp_path = Path("tools/mixins/build_valhalla_isochrones/mixin_iso_exporter.py")
        iso_exp_code = read_code_without_comments(iso_exp_path) if iso_exp_path.exists() else ""
        for stage_id in self.get_spec_perimeters("GLOBAL-ARC-43"):
            exec_file, logic_file = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
            logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
            delegated_ok = "ValhallaIsochronesTool" in logic_code and "ROW_GROUP_SIZE" in iso_exp_code
            if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code and not delegated_ok:
                violations.append(f"{stage_id}: missing strict_row_group=True or ROW_GROUP_SIZE")

        if violations:
            pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))
