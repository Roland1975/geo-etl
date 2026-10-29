# tests/global_arc/geometry/test_GLOBAL_ARC_10_epsg4326_and_always_xy_ban.py
# VERSION ID: 01

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc10Epsg4326AndAlwaysXyBan(BaseGeoETLTest):
    """[GLOBAL-ARC-10] Static Meta-Test: EPSG:4326 Ban, always_xy=true, Lambda Syntax & Pinned Requirements."""

    def test_GLOBAL_ARC_10_ban_epsg_4326_in_code_and_sql(self) -> None:
        forbidden_re = re.compile(r"['\"]EPSG:4326['\"]", re.IGNORECASE)
        deprecated_lambda_re = re.compile(r"\b(?:list_transform|list_filter)\s*\([^;)]*->", re.IGNORECASE | re.DOTALL)
        target_files = (
            sorted(Path("core").rglob("*.py"))
            + sorted(Path("executors").glob("*.py"))
            + sorted(Path("steps").rglob("*.py"))
            + sorted(Path("core/sql").glob("*.sql"))
            + sorted(Path("tests/reg").rglob("*.py"))
        )
        violations = []

        if "SET geometry_always_xy = true" not in read_code_without_comments(Path("core/engine.py")):
            violations.append("core/engine.py: Missing 'SET geometry_always_xy = true'")

        for fpath in target_files:
            if not fpath.exists():
                continue
            clean_code = read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
            for line_no, line in enumerate(clean_code.splitlines(), start=1):
                if forbidden_re.search(line):
                    violations.append(f"{fpath.as_posix()}:{line_no}: {line.strip()}")
            for lam_match in deprecated_lambda_re.finditer(clean_code):
                line_num = clean_code[:lam_match.start()].count("\n") + 1
                violations.append(f"{fpath.as_posix()}:{line_num}: Deprecated lambda '->' -> {lam_match.group(0).strip()}")
            for match in re.finditer(r"ST_Transform\s*\(", clean_code):
                idx, depth = match.end(), 1
                while idx < len(clean_code) and depth > 0:
                    depth += (1 if clean_code[idx] == "(" else (-1 if clean_code[idx] == ")" else 0))
                    idx += 1
                call_expr = clean_code[match.start():idx]
                if not re.search(r",\s*true\s*\)$", call_expr, flags=re.IGNORECASE | re.DOTALL):
                    line_num = clean_code[:match.start()].count("\n") + 1
                    violations.append(f"{fpath.as_posix()}:{line_num}: ST_Transform without always_xy=true -> {call_expr.strip()}")

        for line_no, raw_req in enumerate(Path("requirements.txt").read_text(encoding="utf-8").splitlines(), start=1):
            clean_req = raw_req.split("#")[0].strip()
            if clean_req and ("==" not in clean_req or any(op in clean_req for op in (">=", "~=", "<="))):
                violations.append(f"requirements.txt:{line_no}: Unpinned dependency '{clean_req}'")

        if violations:
            pytest.fail("[GLOBAL-ARC-10] Static compliance violation:\n" + "\n".join(violations))