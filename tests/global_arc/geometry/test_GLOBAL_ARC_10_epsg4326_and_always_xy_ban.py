# tests/global_arc/geometry/test_GLOBAL_ARC_10_epsg4326_and_always_xy_ban.py

from pathlib import Path
import re
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments


class TestGlobalArc10Epsg4326AndAlwaysXyBan(BaseGeoETLTest):
    """[GLOBAL-ARC-10] Static Meta-Test: EPSG:4326 Ban, always_xy=true, Lambda Syntax & Pinned Requirements."""

    def test_GLOBAL_ARC_10_ban_epsg_4326_in_code_and_sql(self) -> None:
        forbidden_re = re.compile(r"['\"]EPSG:(?:4326|3812)['\"]", re.IGNORECASE)
        forbidden_unquoted_re = re.compile(r"\bEPSG:(?:4326|3812)\b", re.IGNORECASE)
        deprecated_lambda_re = re.compile(r"\b(?:list_transform|list_filter|list_reduce|list_sort|array_transform)\s*\([^;)]*->", re.IGNORECASE | re.DOTALL)
        always_xy_re = re.compile(r",\s*true\s*\)$", flags=re.IGNORECASE | re.DOTALL)
        export_tpls = sorted(Path("config/templates/exports").glob("*.yaml"))
        tool_tests = sorted(Path("tests/tool").rglob("*.py"))
        assert export_tpls and tool_tests, "[GLOBAL-ARC-10] Empty export_tpls or tool_tests scan scope"
        target_files = (
            [Path("main.py")]
            + sorted(Path("config").rglob("*.py"))
            + sorted(Path("config/contracts").rglob("*.yaml"))
            + export_tpls
            + sorted(Path("config/ini").glob("*.ini"))
            + sorted(Path("config/csv").glob("*.csv"))
            + sorted(Path("core").rglob("*.py"))
            + sorted(Path("executors").rglob("*.py"))
            + sorted(Path("tools").rglob("*.py"))
            + sorted(Path("core/sql").rglob("*.sql"))
            + sorted(Path("tests/reg").rglob("*.py"))
            + tool_tests
        )
        violations = []

        if "SET geometry_always_xy = true" not in read_code_without_comments(Path("core/engine.py")):
            violations.append("core/engine.py: Missing 'SET geometry_always_xy = true'")

        for fpath in target_files:
            if not fpath.exists():
                continue
            is_cfg_text = fpath.suffix in (".yaml", ".ini", ".csv")
            clean_code = (
                fpath.read_text(encoding="utf-8")
                if is_cfg_text
                else read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
            )
            active_re = forbidden_unquoted_re if is_cfg_text else forbidden_re
            for line_no, line in enumerate(clean_code.splitlines(), start=1):
                if active_re.search(line):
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
                if not always_xy_re.search(call_expr):
                    line_num = clean_code[:match.start()].count("\n") + 1
                    violations.append(f"{fpath.as_posix()}:{line_num}: ST_Transform without always_xy=true -> {call_expr.strip()}")

        bad_transform = "SELECT ST_Transform(g, 'OGC:CRS84', 'EPSG:3035') FROM t"
        bad_match = re.search(r"ST_Transform\s*\(", bad_transform)
        assert bad_match is not None
        b_idx, b_depth = bad_match.end(), 1
        while b_idx < len(bad_transform) and b_depth > 0:
            b_depth += (1 if bad_transform[b_idx] == "(" else (-1 if bad_transform[b_idx] == ")" else 0))
            b_idx += 1
        assert not always_xy_re.search(bad_transform[bad_match.start():b_idx])
        assert forbidden_unquoted_re.search("crs: EPSG:4326") and forbidden_unquoted_re.search("srid: EPSG:3812")

        for line_no, raw_req in enumerate(Path("requirements.txt").read_text(encoding="utf-8").splitlines(), start=1):
            clean_req = raw_req.split("#")[0].strip()
            if clean_req and ("==" not in clean_req or any(op in clean_req for op in (">=", "~=", "<="))):
                violations.append(f"requirements.txt:{line_no}: Unpinned dependency '{clean_req}'")

        if violations:
            pytest.fail("[GLOBAL-ARC-10] Static compliance violation:\n" + "\n".join(violations))