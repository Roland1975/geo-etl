# tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_callbacks.py
# VERSION ID: 01

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest


class TestGlobalArc39NoSqlInCallbacks(BaseGeoETLTest):
    """[GLOBAL-ARC-39] Ensures no SQL execution is performed inside UDF progress callbacks."""

    def test_GLOBAL_ARC_39_no_sql_in_udf_callbacks(self) -> None:
        for routing_file in [Path("core/logic_build_isochrones.py")]:
            if not routing_file.exists():
                continue
            content = routing_file.read_text(encoding="utf-8")
            match = re.search(r"def _update_progress.*?(?=^\s+def |\Z)", content, re.MULTILINE | re.DOTALL)
            if match:
                clean_body = "\n".join([line.split("#")[0] for line in match.group(0).splitlines()])
                if "conn.execute" in clean_body or "conn.sql" in clean_body:
                    pytest.fail(
                        f"[GLOBAL-ARC-39] Anti-Deadlock Violation: SQL execution found in '_update_progress' ({routing_file.name})."
                    )