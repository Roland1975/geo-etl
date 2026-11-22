# tests/tool/night_auditor/test_TOOL_DEVEX_04_high_thinking_settings.py
# VERSION ID: 02

import json
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.mixins.night_auditor import NightSettingsMixin
from tools.night_auditor import DEFAULT_AGY_MODEL, _ensure_high_thinking_settings, invoke_gemini_headless


class TestToolDevex04HighThinkingSettings(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04] Validates idempotent Antigravity CLI settings.json configuration without losing OAuth tokens."""

    def test_TOOL_DEVEX_04_ensure_high_thinking_settings_idempotent(self) -> None:
        settings_file = self.tmp_path / ".gemini" / "settings.json"
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        settings_file.write_text(
            json.dumps({
                "selectedAuthType": "oauth-personal",
                "oauth": {"refresh_token": "ultra_oauth_secret_token"},
                "theme": "Dark",
            }),
            encoding="utf-8",
        )

        _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)
        _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)

        updated = json.loads(settings_file.read_text(encoding="utf-8"))
        assert updated["selectedAuthType"] == "oauth-personal"
        assert updated["oauth"]["refresh_token"] == "ultra_oauth_secret_token"
        assert updated["model"] == "gemini-4-neon-high" and updated["effort"] == "high"
        assert updated["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "HIGH"}

        _ensure_high_thinking_settings(model="gemini-3.8-flash-low", effort="low", settings_path=settings_file)
        updated_low = json.loads(settings_file.read_text(encoding="utf-8"))
        assert updated_low["model"] == "gemini-3.8-flash-low" and updated_low["effort"] == "low"
        assert updated_low["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "LOW"}

        with pytest.raises(ValueError, match="Invalid effort level"):
            _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="invalid_level", settings_path=settings_file)

        assert NightSettingsMixin.resolve_model_and_effort("gemini-4-neon-medium") == ("gemini-4-neon-medium", "medium")
        assert NightSettingsMixin.resolve_model_and_effort("argon-high") == ("gemini-4-argon-high", "high")
        assert NightSettingsMixin.resolve_model_and_effort("claude-sonnet-5-5", "xhigh") == ("claude-sonnet-5-5", "xhigh")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\] Invalid effort level"):
            NightSettingsMixin.resolve_model_and_effort("gemini-4-neon-high", "bad_effort")

        assert NightSettingsMixin.resolve_phase_models() == ("gemini-4-neon-high", "high", "gemini-4-neon-medium", "medium")
        assert NightSettingsMixin.resolve_phase_models(model="argon-high") == ("gemini-4-argon-high", "high", "gemini-4-argon-high", "high")
        assert NightSettingsMixin.resolve_phase_models(inv_model="neon-xhigh", run_model="argon-medium") == (
            "gemini-4-neon-xhigh", "xhigh", "gemini-4-argon-medium", "medium"
        )

        with patch("tools.mixins.night_auditor.mixin_night_cli_runner.subprocess.run", return_value=MagicMock(stdout="OK")) as m_run:
            invoke_gemini_headless("prompt", "payload", model="gemini-4-neon-high", effort="high")
            cmd_sfx = m_run.call_args_list[0].args[0]
            assert "--model" in cmd_sfx and "gemini-4-neon-high" in cmd_sfx and "--effort" not in cmd_sfx
            invoke_gemini_headless("prompt", "payload", model="claude-sonnet-5-5", effort="high")
            cmd_nosfx = m_run.call_args_list[1].args[0]
            assert "--model" in cmd_nosfx and "claude-sonnet-5-5" in cmd_nosfx and "--effort" in cmd_nosfx