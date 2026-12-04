# tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_callbacks.py

import ast
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc39NoSqlInCallbacks(BaseGeoETLTest):
    """[GLOBAL-ARC-39] Ensures no SQL execution is performed inside Valhalla HTTP client helpers and worker callbacks."""

    def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks(self) -> None:
        target_file = Path("core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py")
        assert target_file.exists(), f"Missing {target_file.as_posix()}"

        clean_body = read_code_without_comments(target_file)
        if ".execute(" in clean_body or ".sql(" in clean_body:
            pytest.fail(
                f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in {target_file.name}."
            )

        callback_specs = [
            (Path("core/utils/execution/exec_batch_runner.py"), {"call_valhalla_matrix_batch"}),
            (Path("core/logic_route_valhalla_sparse_res11.py"), {"_call_valhalla_sparse_batch"}),
            (
                Path("core/logic_probe_regional_macro_routes.py"),
                {"_call_valhalla_macro_batch", "_probe_single_parent_route"},
            ),
            (
                Path("tools/mixins/build_valhalla_isochrones/mixin_iso_fetcher.py"),
                {"_fetch_single_origin_wkb", "fetch_isochrone_wkb_chunk"},
            ),
        ]
        for py_path, fn_names in callback_specs:
            assert py_path.exists(), f"Missing {py_path.as_posix()}"
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=py_path.as_posix())
            found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in fn_names:
                    found.add(node.name)
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                            if sub.func.attr in ("execute", "sql"):
                                pytest.fail(
                                    f"[GLOBAL-ARC-39] Anti-Deadlock Violation: .{sub.func.attr}() in {py_path.name}::{node.name}"
                                )
            assert found == fn_names, f"Missing expected Valhalla callbacks in {py_path.name}: {fn_names - found}"
