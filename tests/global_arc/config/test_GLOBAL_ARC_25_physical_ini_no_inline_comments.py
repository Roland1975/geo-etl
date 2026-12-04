# tests/global_arc/config/test_GLOBAL_ARC_25_physical_ini_no_inline_comments.py

from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25PhysicalIniNoInlineComments(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Scans all config/ini/*.ini files to forbid inline comments (; or #)."""

    def test_GLOBAL_ARC_25_physical_ini_no_inline_comments(self) -> None:
        ini_files = sorted(Path("config/ini").glob("*.ini"))
        if Path("override").exists():
            ini_files.extend(sorted(Path("override").glob("*.ini")))
        assert len(ini_files) > 0, "No INI files found in config/ini/."

        violations = []
        for ini_file in ini_files:
            for line_no, raw_line in enumerate(ini_file.read_text(encoding="utf-8").splitlines(), start=1):
                stripped = raw_line.strip()
                if not stripped or stripped.startswith(";") or stripped.startswith("#"):
                    continue
                if self.has_inline_comment(stripped):
                    violations.append(f"{ini_file.as_posix()}:{line_no}: {stripped}")

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-25] Inline comment violation detected in physical INI files:\n"
                + "\n".join(violations)
            )