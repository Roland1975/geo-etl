# tests/tool/night_auditor/test_TOOL_DEVEX_04_fail_fast_cli_error.py
# VERSION ID: 01

import subprocess
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.night_auditor import run_night_auditor


class TestToolDevex04FailFastCliError(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-27] & [TOOL-DEVEX-04] Validates Fail-Fast exception bubbling when agy returns non-zero."""

    @patch("tools.night_auditor.subprocess.run")
    def test_TOOL_DEVEX_04_fail_fast_on_agy_cli_error(self, mock_subproc: MagicMock) -> None:
        run_dir = self.tmp_path / "data" / "runs" / "ISO_20261016T235900"
        run_dir.mkdir(parents=True)
        (self.tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")

        mock_subproc.side_effect = subprocess.CalledProcessError(returncode=1, cmd=["agy"])

        with pytest.raises(subprocess.CalledProcessError):
            run_night_auditor(
                missions_str="mission_1",
                root_dir=self.tmp_path,
                settings_path=self.tmp_path / ".gemini" / "settings.json",
            )