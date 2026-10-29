# tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py
# VERSION ID: 01

import re
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25NoPermissiveGet(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Static Meta-Test forbidding config.get(), inputs_dict.get() and silent fallbacks."""

    def test_GLOBAL_ARC_25_no_permissive_config_get_in_codebase(self) -> None:
        forbidden_re = re.compile(
            r"\b(?:self\.)?config\.get\s*\("
            r"|\bCONFIG\.get\s*\("
            r"|\b(?:self\.)?inputs_dict\.get\s*\("
            r"|\bDEFAULT_INCLUDED_SCHEMAS\b"
            r"|\bDEFAULT_THEME_DIMS\b"
            r"|\bDEFAULT_ACCESSIBILITY_TARGETS\b"
            r"|if\s+['\"](?:global\.active_h3_resolution|global\.origin_anchor_h3_resolution|"
            r"build_isochrones\.habitable_roads_classes|compute_metrics\.included_schemas|"
            r"global\.cube_theme_dimensions|global\.transit_route_types)['\"]\s+in\s+(?:self\.)?config"
        )
        violations = []
        for d in (Path("core"), Path("executors"), Path("steps"), Path("tools")):
            if not d.exists():
                continue
            for py_file in sorted(d.rglob("*.py")):
                clean_code = read_code_without_comments(py_file)
                for idx, line in enumerate(clean_code.splitlines(), start=1):
                    if forbidden_re.search(line):
                        violations.append(f"{py_file.as_posix()}:{idx}: {line.strip()}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-25] Permissive .get() or silent fallback detected in production modules:\n"
                + "\n".join(violations)
            )