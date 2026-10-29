# tests/tool/night_auditor/test_TOOL_DEVEX_04_high_thinking_settings.py
# VERSION ID: 01

import json
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.night_auditor import DEFAULT_AGY_MODEL, _ensure_high_thinking_settings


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
        assert updated["model"] == "gemini-4-argon-high" and updated["effort"] == "high"
        assert updated["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "HIGH"}

        _ensure_high_thinking_settings(model="gemini-3.8-flash-low", effort="low", settings_path=settings_file)
        updated_low = json.loads(settings_file.read_text(encoding="utf-8"))
        assert updated_low["model"] == "gemini-3.8-flash-low" and updated_low["effort"] == "low"
        assert updated_low["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "LOW"}

        with pytest.raises(ValueError, match="Invalid effort level"):
            _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="invalid_level", settings_path=settings_file)