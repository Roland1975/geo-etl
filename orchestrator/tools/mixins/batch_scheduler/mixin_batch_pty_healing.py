# tools/mixins/batch_scheduler/mixin_batch_pty_healing.py
"""[ORCH-AGY-01] Orthogonal PTY startup self-healing, slash-menu anti-stall, and workspace trust guard mixin."""

import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any, Callable, IO, List, Optional, Set, Tuple

from tools.mixins.batch_scheduler.mixin_agy_pty_filter import AgyPtyFilterMixin
from tools.mixins.batch_scheduler.mixin_agy_settings import DEFAULT_MAX_TIMEOUT

DEFAULT_UNSTALL_SCHEDULE: Tuple[float, ...] = (15.0, 45.0)
DEFAULT_STARTUP_STALL_TIMEOUT: float = 75.0
DEFAULT_MAX_STARTUP_RETRIES: int = 3
PTY_STARTUP_STALL_MARKER: str = "[PTY_STARTUP_STALL]"
PTY_WORKSPACE_TRUST_MARKER: str = "[PTY_WORKSPACE_TRUST_PROMPT]"
_WORKSPACE_TRUST_PROMPT_RE = re.compile(r"(?:do you trust|trust this workspace|trust the files in this folder)", re.IGNORECASE)

_SLASH_MENU_CHROME_RE = re.compile(
    r"(?:(?<!\S)/(?:add-dir|agents|artifact|btw|changelog)\b|"
    r"↑/↓\s*Navigate\s*·\s*enter\s*Select|tab\s+Complete|"
    r"Add a directory to the workspace|List available custom agents|View and review artifacts|"
    r"↓\s*\d+\s+more|^\s*/\s*$|Models\s*&\s*Quota|esc\s+Close)",
    re.MULTILINE,
)
_STARTUP_CHROME_RE = re.compile(
    r"(?:\? for shortcuts|Antigravity CLI|Google AI Ultra|Gemini 4\b|Claude\b|GPT-OSS|"
    r"Models\s*&\s*Quota|Weekly Limit Remaining|Five Hour Limit Remaining|Refreshes in|"
    r"Quota available|Quota:|Loading quota summary|esc\s+Close|Account:|↑/↓\s*Scroll|"
    r"^>\s*$|^❯\s*$|^/app(?:/[^\s]*)?$|^\[Pasted text|^\[[█░]+\]|^\d{1,3}[hms]$|"
    r"^\S+@\S+\.\S+$|└ Tip:|Press ctrl\+|Use /|^─+$|▄▀▀|▀▀▀|^/[a-z][a-z0-9_-]*\s{2,}|(?:Press\s+)?esc to interrupt|Model Selection)",
    re.MULTILINE,
)
_USEFUL_ACTIVITY_RE = re.compile(
    r"(?:\b(?:Thought|Thinking|Ran|Running|Explored|Edited|Created|Wrote|Checked|Generating|Working)\b|"
    r"esc to cancel|\[TÉLÉMÉTRIE|===\s*RAPPORT DE CLÔTURE\s*===|\b[1-9]\d*\s+task\(s\)\s*·\s*/tasks\b)"
)
_ECHOCTL_BP_RE = re.compile(r"\^\[\[(?:200|201)~|\^\[")


class BatchPtyHealingMixin:
    """[ORCH-AGY-01] Orthogonal PTY startup self-healing, slash-menu anti-stall, and workspace trust guard mixin."""

    @staticmethod
    def sanitize_pty_prompt_payload(payload: str) -> str:
        """[ORCH-AGY-01] Prefix leading '/' payloads with a space to prevent TUI slash-menu autocomplete activation."""
        if not payload:
            return payload
        if payload.startswith("/"):
            return " " + payload
        stripped = payload.lstrip("\r\n")
        if stripped.startswith("/"):
            return " " + stripped
        return payload

    @staticmethod
    def has_useful_pty_activity(raw_text: str, prompt_norm: str = "") -> bool:
        """[ORCH-AGY-01] Return True once real model/tool activity or substantive text appears outside TUI chrome."""
        cleaned = AgyPtyFilterMixin.clean_ansi(raw_text)
        if not cleaned:
            return False
        non_echo: List[str] = []
        for raw_ln in cleaned.splitlines():
            s = _ECHOCTL_BP_RE.sub("", raw_ln).strip()
            if not s or not s.strip("│|─ \t") or _SLASH_MENU_CHROME_RE.search(s) or _STARTUP_CHROME_RE.search(s):
                continue
            if prompt_norm:
                norm_s = " ".join(s.lstrip(">❯•-*│| ").split())
                if len(norm_s) >= 12 and norm_s in prompt_norm:
                    continue
            non_echo.append(s)
        if any(_USEFUL_ACTIVITY_RE.search(ln) for ln in non_echo):
            return True
        if any(_WORKSPACE_TRUST_PROMPT_RE.search(ln) for ln in non_echo):
            return False
        return any(len(ln) >= 3 and any(ch.isalnum() for ch in ln) for ln in non_echo)

    @staticmethod
    def attempt_pty_tui_unstall(
        master_fd: int,
        buffer_text: str,
        elapsed_s: float,
        fired_steps: Set[int],
        schedule: Tuple[float, ...] = DEFAULT_UNSTALL_SCHEDULE,
        prompt_norm: str = "",
        log_handle: Optional[IO[str]] = None,
    ) -> bool:
        """[ORCH-AGY-01] Fail-Fast on workspace trust modal or send ESC+Enter in-place to dismiss a stalled slash menu."""
        cleaned = AgyPtyFilterMixin.clean_ansi(buffer_text)
        non_echo: List[str] = []
        for raw_ln in cleaned.splitlines():
            s = _ECHOCTL_BP_RE.sub("", raw_ln).strip()
            if not s or not s.strip("│|─ \t") or _SLASH_MENU_CHROME_RE.search(s) or _STARTUP_CHROME_RE.search(s):
                continue
            if prompt_norm:
                norm_s = " ".join(s.lstrip(">❯•-*│| ").split())
                if len(norm_s) >= 12 and norm_s in prompt_norm:
                    continue
            non_echo.append(s)
        if not any(_USEFUL_ACTIVITY_RE.search(ln) for ln in non_echo) and any(
            _WORKSPACE_TRUST_PROMPT_RE.search(ln) for ln in non_echo
        ):
            raise RuntimeError(
                f"[ORCH-AGY-01] {PTY_WORKSPACE_TRUST_MARKER} Interactive workspace trust prompt detected in PTY stream; "
                "register target path in ~/.gemini/antigravity-cli/settings.json trustedWorkspaces."
            )
        if BatchPtyHealingMixin.has_useful_pty_activity(buffer_text, prompt_norm=prompt_norm):
            return False
        has_slash = bool(_SLASH_MENU_CHROME_RE.search(cleaned))
        for idx, threshold in enumerate(schedule):
            if idx not in fired_steps and elapsed_s >= threshold and (has_slash or idx >= 1):
                fired_steps.add(idx)
                try:
                    w1 = os.write(master_fd, b"\x1b")
                    if w1 <= 0:
                        raise RuntimeError("[ORCH-AGY-01] Zero bytes written to PTY master descriptor during ESC unstall.")
                    time.sleep(min(0.15, max(0.01, threshold * 0.25)))
                    w2 = os.write(master_fd, b"\r")
                    if w2 <= 0:
                        raise RuntimeError("[ORCH-AGY-01] Zero bytes written to PTY master descriptor during Enter unstall.")
                except OSError as exc:
                    raise RuntimeError(f"[ORCH-AGY-01] PTY master write failed during TUI unstall: {exc}") from exc
                if log_handle is not None:
                    kind = "TUI slash-menu stall" if has_slash else "silent TUI startup stall"
                    log_handle.write(
                        f"[BATCH SELF-HEALING] {kind} detected at t={elapsed_s:.1f}s "
                        f"(unstall {idx + 1}/{len(schedule)}); sending ESC+Enter\n"
                    )
                    log_handle.flush()
                return True
        return False

    @staticmethod
    def run_phase_with_self_healing(
        attempt_fn: Callable[[int, int, float], Any],
        max_timeout: float = DEFAULT_MAX_TIMEOUT,
        max_startup_retries: int = DEFAULT_MAX_STARTUP_RETRIES,
        log_path: Optional[Path] = None,
        raw_log_path: Optional[Path] = None,
        start_wall: Optional[float] = None,
    ) -> Any:
        """[ORCH-AGY-01] Retry silent PTY startup stalls transparently without resetting the global phase timeout budget."""
        if max_timeout <= 0.0:
            raise ValueError(f"[ORCH-AGY-01] max_timeout must be strictly positive, got {max_timeout}.")
        if max_startup_retries < 1:
            raise ValueError(f"[ORCH-AGY-01] max_startup_retries must be >= 1, got {max_startup_retries}.")
        wall_start = start_wall if start_wall is not None else time.monotonic()
        for attempt in range(1, max_startup_retries + 1):
            remaining_max = max_timeout - (time.monotonic() - wall_start)
            if remaining_max <= 0.0:
                raise TimeoutError(
                    f"[ORCH-AGY-01] Global phase timeout ({max_timeout}s) exhausted before attempt {attempt}/{max_startup_retries}."
                )
            try:
                return attempt_fn(attempt, max_startup_retries, remaining_max)
            except TimeoutError as exc:
                if PTY_STARTUP_STALL_MARKER not in str(exc):
                    raise TimeoutError(
                        f"[ORCH-AGY-01] Non-startup phase timeout on attempt {attempt}/{max_startup_retries}: {exc}"
                    ) from exc
                if attempt >= max_startup_retries:
                    raise TimeoutError(
                        f"[ORCH-AGY-01] TUI startup stall persisted after {attempt}/{max_startup_retries} self-healing attempts: {exc}"
                    ) from exc
                rem_after = max_timeout - (time.monotonic() - wall_start)
                if rem_after <= 0.0:
                    raise TimeoutError(
                        f"[ORCH-AGY-01] Global phase timeout ({max_timeout}s) exhausted after attempt {attempt}/{max_startup_retries}."
                    ) from exc
                has_slash = False
                if raw_log_path is not None and raw_log_path.is_file() and raw_log_path.stat().st_size > 0:
                    probe_txt = AgyPtyFilterMixin.clean_ansi(raw_log_path.read_text(encoding="utf-8", errors="replace"))
                    if "--- [USAGE DÉBUT] ---" in probe_txt:
                        post_u = probe_txt.split("--- [USAGE DÉBUT] ---", 1)[1]
                        probe_txt = post_u.split("esc Close", 1)[1] if "esc Close" in post_u else post_u
                    has_slash = bool(_SLASH_MENU_CHROME_RE.search(probe_txt))
                    shutil.copy2(raw_log_path, raw_log_path.with_name(f"{raw_log_path.stem}.aborted_attempt{attempt}.log"))
                if raw_log_path is not None:
                    raw_log_path.write_text("", encoding="utf-8")
                if log_path is not None:
                    log_path.write_text("", encoding="utf-8")
                stall_kind = "TUI slash-menu stall" if has_slash else "silent TUI startup stall"
                notice = (
                    f"[BATCH SELF-HEALING] {stall_kind} detected at startup "
                    f"(attempt {attempt}/{max_startup_retries}); resuming phase seamlessly\n"
                )
                try:
                    sys.stdout.write(notice)
                    sys.stdout.flush()
                except OSError:
                    pass
                if log_path is not None:
                    with open(log_path, "a", encoding="utf-8") as log_f:
                        log_f.write(notice)
                        log_f.flush()
        raise TimeoutError(f"[ORCH-AGY-01] Self-healing loop exhausted {max_startup_retries} startup attempts.")
