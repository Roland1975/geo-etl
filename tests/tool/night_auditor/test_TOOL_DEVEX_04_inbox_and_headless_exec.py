# tests/tool/night_auditor/test_TOOL_DEVEX_04_inbox_and_headless_exec.py
# VERSION ID: 02

from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.night_auditor import extract_active_inbox_questions, run_night_auditor


class TestToolDevex04InboxAndHeadlessExec(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04], [GLOBAL-ARC-4] & [GLOBAL-ARC-14] Validates empty Inbox short-circuit and headless execution."""

    @patch("tools.night_auditor.subprocess.run")
    def test_TOOL_DEVEX_04_inbox_short_circuit_and_headless_execution(self, mock_subproc: MagicMock) -> None:
        run_dir = self.tmp_path / "data" / "runs" / "ISO_20261016T230000"
        run_dir.mkdir(parents=True)
        (self.tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
        settings_file = self.tmp_path / ".gemini" / "settings.json"
        inbox_file = self.tmp_path / "docs" / "night_questions.md"
        inbox_file.parent.mkdir(parents=True)

        inbox_file.write_text("# docs/night_questions.md\n<!-- comment only -->\n## Active Questions\n", encoding="utf-8")
        assert extract_active_inbox_questions(inbox_file) == ""

        reports_empty = run_night_auditor(
            missions_str="inbox", root_dir=self.tmp_path, settings_path=settings_file, inbox_path=inbox_file
        )
        assert reports_empty == [] and mock_subproc.call_count == 0

        inbox_file.write_text(
            "# docs/night_questions.md\n## Active Questions\n- How can we optimize Z-Order range skipping?\n",
            encoding="utf-8",
        )
        mock_subproc.return_value = MagicMock(stdout="# Deep Architectural Answer\nValidated [GLOBAL-ARC-50].")

        reports_active = run_night_auditor(
            missions_str="mission_1,inbox", model="gemini-3.8-flash-low", effort="low",
            root_dir=self.tmp_path, settings_path=settings_file, inbox_path=inbox_file,
        )
        assert len(reports_active) == 2 and mock_subproc.call_count == 2

        night_audits_dir = run_dir / "night_audits"
        for fname in ("00_defaults.yaml", "01_mission_1.yaml", "05_inbox.yaml", "night_questions.md", "payload_manifest.log"):
            assert (night_audits_dir / fname).exists()

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            run_night_auditor(
                run_dir_override=str(self.tmp_path / "missing_run"),
                root_dir=self.tmp_path,
                settings_path=settings_file,
                inbox_path=inbox_file,
            )