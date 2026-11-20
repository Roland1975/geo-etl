# tools/mixins/night_auditor/mixin_night_settings.py
# VERSION ID: 02

import json
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple

from tools.mixins.night_auditor.mixin_night_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_EFFORT_LEVELS,
)


class NightSettingsMixin:
    """[TOOL-DEVEX-04] Antigravity CLI binary resolver and high-thinking settings configurator mixin."""

    @staticmethod
    def _resolve_agy_binary() -> str:
        cands = (
            shutil.which("agy"),
            Path.home() / ".local/bin/agy",
            Path("/usr/local/bin/agy"),
        )
        return next((Path(c).as_posix() for c in cands if c and Path(c).exists()), "agy")

    @staticmethod
    def resolve_model_and_effort(
        model: Optional[str] = None,
        effort: Optional[str] = None,
    ) -> Tuple[str, str]:
        clean_model = (model or "").strip() or DEFAULT_AGY_MODEL
        suffix = clean_model.rsplit("-", 1)[-1].lower() if "-" in clean_model else ""
        clean_effort = (effort or "").strip().lower() or (
            suffix if suffix in VALID_EFFORT_LEVELS else DEFAULT_AGY_EFFORT
        )
        if clean_effort not in VALID_EFFORT_LEVELS:
            raise ValueError(f"[TOOL-DEVEX-04] Invalid effort level '{clean_effort}'.")
        return clean_model, clean_effort

    @staticmethod
    def _ensure_high_thinking_settings(
        model: str = DEFAULT_AGY_MODEL,
        effort: str = DEFAULT_AGY_EFFORT,
        settings_path: Optional[Path] = None,
    ) -> Path:
        eff = effort.strip().lower()
        if eff not in VALID_EFFORT_LEVELS:
            raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'.")
        target = settings_path or (Path.home() / ".gemini/settings.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = target.read_text(encoding="utf-8").strip() if target.exists() else ""
        data: Dict[str, Any] = json.loads(raw) if raw else {}

        lvl = "LOW" if eff == "low" else ("MEDIUM" if eff == "medium" else "HIGH")
        t_cfg: Dict[str, Any] = {"includeThoughts": False, "thinkingLevel": lvl}
        data.update({"model": model, "effort": eff, "temperature": 0.1, "thinkingConfig": dict(t_cfg)})

        m_cfgs: Dict[str, Any] = (
            data["modelConfigs"] if isinstance(data.get("modelConfigs"), dict) else {}
        )
        raw_ov: List[Any] = (
            m_cfgs["customOverrides"] if isinstance(m_cfgs.get("customOverrides"), list) else []
        )
        kept = [
            it for it in raw_ov
            if isinstance(it, dict) and it.get("model") != model
            and not (isinstance(it.get("match"), dict) and it["match"].get("model") == model)
        ]
        kept.append({
            "match": {"model": model}, "model": model, "effort": eff, "temperature": 0.1,
            "thinkingConfig": dict(t_cfg),
            "generateContentConfig": {"temperature": 0.1, "thinkingConfig": dict(t_cfg)},
        })
        m_cfgs["customOverrides"] = kept
        data["modelConfigs"] = m_cfgs
        target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return target