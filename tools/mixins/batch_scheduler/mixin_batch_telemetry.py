# tools/mixins/batch_scheduler/mixin_batch_telemetry.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] On-the-fly AGY passes & estimated token telemetry scanner mixin."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

_RAN_BULLET_RE = re.compile(r"^\s*[●○•]\s+(Ran\b.*)$", re.MULTILINE)
_PROMPT_END_SEP = "=================================\n"
_USAGE_END_MARKER = "--- [USAGE FIN] ---"
_EMPTY_METRIC = "—"


class BatchTelemetryMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin scanning thinking logs for PASSES and EST_TOK metrics."""

    @staticmethod
    def scan_thinking_log_telemetry(log_path: Path) -> Tuple[int, int]:
        """Count unique AGY Ran passes (excluding prompt preamble and USAGE FIN footer) and total chars in one log."""
        try:
            if not log_path.is_file() or log_path.stat().st_size == 0:
                return (0, 0)
            txt = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return (0, 0)
        total_chars = len(txt)
        body = txt.split(_PROMPT_END_SEP, 1)[1] if _PROMPT_END_SEP in txt else txt
        if _USAGE_END_MARKER in body:
            body = body.rsplit(_USAGE_END_MARKER, 1)[0]
        seen_ran = dict.fromkeys(m.strip() for m in _RAN_BULLET_RE.findall(body) if m.strip())
        return (len(seen_ran), total_chars)

    @staticmethod
    def format_est_tokens(tokens: Optional[int]) -> str:
        """Format estimated token count into compact <=7-char human-readable string or neutral em-dash."""
        if tokens is None:
            return _EMPTY_METRIC
        val = max(0, int(tokens))
        if val < 1000:
            return f"~{val}"
        if val < 100_000:
            return f"~{val / 1000.0:.1f}k"
        return f"~{round(val / 1000.0)}k"

    @staticmethod
    def summarize_step_telemetry(step_dir: Path) -> Tuple[Optional[int], Optional[int]]:
        """Aggregate passes and estimated tokens (chars // 4) across inv, run, and heal_attempt*.log in one step."""
        if not step_dir.is_dir():
            return (None, None)
        try:
            heal_logs = sorted(step_dir.glob("heal_attempt*.log"))
        except OSError:
            heal_logs = []
        candidates: List[Path] = [step_dir / "inv_thinking.log", step_dir / "run_thinking.log", *heal_logs]
        total_passes, total_chars, has_data = 0, 0, False
        for lp in candidates:
            try:
                if not lp.is_file() or lp.stat().st_size == 0:
                    continue
            except OSError:
                continue
            passes, chars = BatchTelemetryMixin.scan_thinking_log_telemetry(lp)
            if chars > 0:
                has_data = True
                total_passes += passes
                total_chars += chars
        if not has_data:
            return (None, None)
        return (total_passes, total_chars // 4)

    def summarize_batch_telemetry(
        self: Any,
        batch_dir: Path,
        step_row: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, str]:
        """Return formatted (PASSES, EST_TOK) pair for a single step_row or aggregated across an entire batch_dir."""
        if not batch_dir.is_dir():
            return (_EMPTY_METRIC, _EMPTY_METRIC)
        if step_row is not None:
            seq = str(step_row.get("seq") or "").strip()
            sid = str(step_row.get("source_id") or "").strip()
            slug = str(step_row.get("slug") or "").strip()
            cand_dir = batch_dir / f"{seq}__{sid}_{slug}"
            target_dir: Optional[Path] = cand_dir if cand_dir.is_dir() else None
            if target_dir is None and seq:
                try:
                    cands = sorted(d for d in batch_dir.glob(f"{seq}__*") if d.is_dir())
                except OSError:
                    cands = []
                if cands:
                    target_dir = cands[0]
            if target_dir is None:
                return (_EMPTY_METRIC, _EMPTY_METRIC)
            passes, est_tok = self.summarize_step_telemetry(target_dir)
            if passes is None or est_tok is None:
                return (_EMPTY_METRIC, _EMPTY_METRIC)
            return (str(passes), self.format_est_tokens(est_tok))
        try:
            step_dirs = sorted(d for d in batch_dir.iterdir() if d.is_dir() and "__" in d.name)
        except OSError:
            return (_EMPTY_METRIC, _EMPTY_METRIC)
        total_passes, total_tokens, has_data = 0, 0, False
        for sd in step_dirs:
            p, t = self.summarize_step_telemetry(sd)
            if p is not None and t is not None:
                has_data = True
                total_passes += p
                total_tokens += t
        if not has_data:
            return (_EMPTY_METRIC, _EMPTY_METRIC)
        return (str(total_passes), self.format_est_tokens(total_tokens))
