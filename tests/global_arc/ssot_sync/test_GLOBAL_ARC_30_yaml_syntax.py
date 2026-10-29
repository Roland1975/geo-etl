# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py
# VERSION ID: 01

from pathlib import Path
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin


class TestGlobalArc30YamlSyntax(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] Verifies that all YAML files across config/ and docs/ parse cleanly."""

    def test_GLOBAL_ARC_30_yaml_syntax_integrity(self) -> None:
        yaml_files = [yf for d in (Path("config"), Path("docs")) if d.exists() for yf in d.rglob("*.yaml")]
        assert len(yaml_files) > 0, "No YAML files found for audit."

        violations = []
        for yf in yaml_files:
            try:
                yaml.safe_load(yf.read_text(encoding="utf-8"))
            except Exception as e:
                violations.append(f"- {yf.as_posix()}: {str(e).strip()}")

        if violations:
            pytest.fail("[GLOBAL-ARC-30] YAML syntax violation detected:\n" + "\n".join(violations))