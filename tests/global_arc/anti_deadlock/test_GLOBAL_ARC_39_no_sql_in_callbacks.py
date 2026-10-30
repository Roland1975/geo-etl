# tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_callbacks.py
# VERSION ID: 03

from pathlib import Path
import re
import pytest

from tests.base_test import BaseGeoETLTest


class TestGlobalArc39NoSqlInCallbacks(BaseGeoETLTest):
    """[GLOBAL-ARC-39] Ensures no SQL execution is performed inside UDF progress callbacks[cite: 1]."""

    def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks(self) -> None:
        target_file = Path("core/mixins/build_isochrones/mixin_valhalla_worker.py")
        assert target_file.exists(), f"Missing {target_file.as_posix()}"

        content = target_file.read_text(encoding="utf-8")
        match = re.search(r"def _update_progress\b.*?(?=^\s+def |\Z)", content, re.MULTILINE | re.DOTALL)
        assert match is not None, (
            f"[GLOBAL-ARC-39] '_update_progress' method not found in {target_file.as_posix()}."
        )

        clean_body = "\n".join(line.split("#")[0] for line in match.group(0).splitlines())
        if ".execute(" in clean_body or ".sql(" in clean_body:
            pytest.fail(
                f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in '_update_progress' ({target_file.name})."
            )