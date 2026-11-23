# tools/mixins/batch_scheduler/mixin_agy_settings.py

from pathlib import Path
import re
import shutil
from typing import Optional, Tuple

from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_INV_MODEL,
    DEFAULT_AGY_RUN_MODEL,
    VALID_EFFORT_LEVELS,
)

_SHORT_GEMINI4_RE = re.compile(r"^(neon|argon|carbon|hydrogen)-(low|medium|high|xhigh)$", re.IGNORECASE)


class AgySettingsMixin:
    """[TOOL-DEVEX-04] Antigravity CLI binary resolver and per-phase model/effort resolver mixin."""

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
        default_model: str = DEFAULT_AGY_INV_MODEL,
    ) -> Tuple[str, str]:
        raw_model = (model or "").strip() or default_model
        m = _SHORT_GEMINI4_RE.match(raw_model)
        clean_model = f"gemini-4-{m.group(1).lower()}-{m.group(2).lower()}" if m else raw_model
        raw_eff = (effort or "").strip().lower()
        if raw_eff and raw_eff not in VALID_EFFORT_LEVELS:
            raise ValueError(f"[TOOL-DEVEX-04] Invalid effort level '{raw_eff}'.")
        suffix = clean_model.rsplit("-", 1)[-1].lower() if "-" in clean_model else ""
        is_gemini4 = clean_model.lower().startswith("gemini-4-")
        clean_effort = suffix if suffix in VALID_EFFORT_LEVELS else (raw_eff or (DEFAULT_AGY_EFFORT if is_gemini4 else ""))
        return clean_model, clean_effort

    @staticmethod
    def resolve_phase_models(
        model: Optional[str] = None,
        inv_model: Optional[str] = None,
        run_model: Optional[str] = None,
        effort: Optional[str] = None,
    ) -> Tuple[str, str, str, str]:
        inv_raw = (inv_model or "").strip() or (model or "").strip() or DEFAULT_AGY_INV_MODEL
        run_raw = (run_model or "").strip() or (model or "").strip() or DEFAULT_AGY_RUN_MODEL
        c_inv_m, c_inv_e = AgySettingsMixin.resolve_model_and_effort(inv_raw, effort, DEFAULT_AGY_INV_MODEL)
        c_run_m, c_run_e = AgySettingsMixin.resolve_model_and_effort(run_raw, effort, DEFAULT_AGY_RUN_MODEL)
        return c_inv_m, c_inv_e, c_run_m, c_run_e
