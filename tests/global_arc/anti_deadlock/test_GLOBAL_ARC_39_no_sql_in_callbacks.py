# tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_callbacks.py
# VERSION ID: 04

from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc39NoSqlInCallbacks(BaseGeoETLTest):
    """[GLOBAL-ARC-39] Ensures no SQL execution is performed inside Valhalla HTTP client helpers."""

    def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks(self) -> None:
        target_file = Path("core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py")
        assert target_file.exists(), f"Missing {target_file.as_posix()}"

        clean_body = read_code_without_comments(target_file)
        if ".execute(" in clean_body or ".sql(" in clean_body:
            pytest.fail(
                f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in {target_file.name}."
            )
