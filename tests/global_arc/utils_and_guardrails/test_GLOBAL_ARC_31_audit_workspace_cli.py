# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_audit_workspace_cli.py
# VERSION ID: 02

from pathlib import Path

from tests.base_test import BaseGeoETLTest
from tools.audit_workspace import EXPECTED_MIXIN_SUBDIRS, run_workspace_audit


class TestGlobalArc31AuditWorkspaceCli(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Validates tools/audit_workspace.py on live repository and synthetic stray cleanup."""

    def test_GLOBAL_ARC_31_audit_workspace_cli_and_stray_cleanup(self) -> None:
        assert run_workspace_audit(root_dir=Path("."), clean_stray=False) == 0

        for sub in EXPECTED_MIXIN_SUBDIRS:
            sub_dir = self.tmp_path / sub
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "__init__.py").write_text(
                f"# {sub}/__init__.py\n# VERSION ID: 01\n", encoding="utf-8"
            )

        valid_mixin = self.tmp_path / "core/mixins/base_processor/mixin_sample.py"
        valid_mixin.write_text(
            "# core/mixins/base_processor/mixin_sample.py\n"
            "# VERSION ID: 01\n\n"
            "class SampleMixin:\n"
            "    def sample_helper(self) -> int:\n"
            "        return 1\n",
            encoding="utf-8",
        )

        stray_flat = self.tmp_path / "tools/mixins/night_cli_runner.py"
        stray_flat.write_text(
            "# tools/mixins/night_cli_runner.py\n"
            "# VERSION ID: 01\n\n"
            "def legacy_fn() -> int:\n"
            "    return 0\n",
            encoding="utf-8",
        )

        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=False) == 1
        assert stray_flat.exists()

        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=True) == 0
        assert not stray_flat.exists()