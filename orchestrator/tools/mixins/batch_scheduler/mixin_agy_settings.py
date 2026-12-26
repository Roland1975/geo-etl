# tools/mixins/batch_scheduler/mixin_agy_settings.py
"""[ORCH-AGY-01] Antigravity CLI binary resolver, per-phase model/effort resolver, and INI timeout resolver."""

import math
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, Mapping, Optional, Tuple

from config.settings import CONFIG
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_INV_MODEL,
    VALID_EFFORT_LEVELS,
)

_SHORT_GEMINI4_RE = re.compile(r"^(neon|argon|carbon|hydrogen)-(low|medium|high|xhigh)$", re.IGNORECASE)
_TIMEOUT_SPECS: Dict[str, Tuple[str, str, str]] = {
    "max": ("batch.max_timeout_sec", "AGY_TIMEOUT", "Timeout"),
    "idle": ("batch.idle_timeout_sec", "AGY_IDLE_TIMEOUT", "Idle timeout"),
    "self_heal": ("batch.self_heal_timeout_sec", "AGY_SELF_HEAL_TIMEOUT", "Self-heal timeout"),
}


class AgySettingsMixin:
    """[ORCH-AGY-01] Antigravity CLI binary resolver, per-phase model/effort resolver, and INI batch timeout resolver mixin."""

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
            raise ValueError(f"[ORCH-AGY-01] Invalid effort level '{raw_eff}'.")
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
        config: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[str, str, str, str]:
        active_cfg: Mapping[str, Any] = CONFIG if config is None else config
        defaults: Dict[str, str] = {}
        for ini_key in ("batch.default_inv_model", "batch.default_run_model"):
            try:
                raw_def = active_cfg[ini_key]
            except KeyError as exc:
                raise KeyError(f"[ORCH-AGY-01] Missing required configuration key '{ini_key}'.") from exc
            if not isinstance(raw_def, str) or not raw_def.strip():
                raise ValueError(f"[ORCH-AGY-01] Configuration key '{ini_key}' must be a non-empty string, got {raw_def!r}.")
            defaults[ini_key] = raw_def.strip()
        def_inv, def_run = defaults["batch.default_inv_model"], defaults["batch.default_run_model"]
        inv_raw = (inv_model or "").strip() or (model or "").strip() or def_inv
        run_raw = (run_model or "").strip() or (model or "").strip() or def_run
        c_inv_m, c_inv_e = AgySettingsMixin.resolve_model_and_effort(inv_raw, effort, def_inv)
        c_run_m, c_run_e = AgySettingsMixin.resolve_model_and_effort(run_raw, effort, def_run)
        return c_inv_m, c_inv_e, c_run_m, c_run_e

    @staticmethod
    def resolve_batch_timeout(
        kind: str,
        override: Optional[float] = None,
        config: Optional[Mapping[str, Any]] = None,
        ignore_env: bool = False,
    ) -> float:
        if kind not in _TIMEOUT_SPECS:
            raise ValueError(f"[ORCH-AGY-01] Unknown batch timeout kind '{kind}'; expected 'max', 'idle' or 'self_heal'.")
        ini_key, env_key, label = _TIMEOUT_SPECS[kind]
        raw: Any
        source: str
        if override is not None:
            raw, source = override, "CLI/argument override"
        elif not ignore_env and env_key in os.environ and os.environ[env_key].strip():
            raw, source = os.environ[env_key].strip(), f"env {env_key}"
        else:
            active_cfg: Mapping[str, Any] = CONFIG if config is None else config
            try:
                raw, source = active_cfg[ini_key], f"INI '{ini_key}'"
            except KeyError as exc:
                raise KeyError(f"[ORCH-AGY-01] Missing required configuration key '{ini_key}'.") from exc
        if isinstance(raw, bool):
            raise ValueError(f"[ORCH-AGY-01] {label} must be a finite positive number ({source}), got bool {raw!r}.")
        try:
            val = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"[ORCH-AGY-01] {label} must be a finite positive number ({source}), got {raw!r}.") from exc
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"[ORCH-AGY-01] {label} must be strictly positive and finite ({source}), got {val}.")
        return val


DEFAULT_MAX_TIMEOUT: float = AgySettingsMixin.resolve_batch_timeout("max", ignore_env=True)
DEFAULT_IDLE_TIMEOUT: float = AgySettingsMixin.resolve_batch_timeout("idle", ignore_env=True)
DEFAULT_SELF_HEAL_TIMEOUT: float = AgySettingsMixin.resolve_batch_timeout("self_heal", ignore_env=True)
