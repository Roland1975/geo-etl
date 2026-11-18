# tools/mixins/night_auditor/mixin_night_pty_filter.py
# VERSION ID: 04

import os
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

_TERM_ID_RE = re.compile(
    r"\x1bP[^\x07\x1b]*(?:\x07|\x1b\\)|\^\[P>\|.*?\^\[\\|\x1b\[\?[0-9;]*c|\^\[\[\?[0-9;]*c",
    re.DOTALL,
)
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CURSOR_MOVE_RE = re.compile(r"\x1b\[\d*(?:;\d*)?[HfABCDG]")
_CSI_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_ORPHAN_CSI_RE = re.compile(
    r"8;id=[^;\s]*;file://[^\s\x1b]*|\d*;;|\[(?:\d+;)+\d*m|\[\d+[mX]|[\ufffa-\ufffd]"
)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BRAILLE_RE = re.compile(r"[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷]")
_CHROME_RE = re.compile(
    r"(?:esc to cancel|\? for shortcuts|└ Tip:|Tip:\s+To disable tips|Start your message with !|"
    r"toggle Show Tips|Press esc to interrupt|Use /fork to branch|external editor for long prompts|"
    r"Antigravity CLI|Google AI Ultra|Gemini 4 Argon|▄▀▀|▀▀▀|^─{15,}$|^>\s*$|^/app$|^\[Pasted text|"
    r"\b\d+\s+task\(s\)\s*·\s*/tasks\b)"
)
_TRANSIENT_RE = re.compile(
    r"^(?:[○●]?\s*(?:Running|Using|Used|Thinking)\b|[○●]\s*\[\d{2}:\d{2}:\d{2}\].*\brunning$|"
    r"(?:Th)?inking\.{0,3}\s*\(|…?\s*\d+\s+more actions|"
    r"\d+\s+(?:tools|files|commands)\s*\(|Reading file\.{0,3}$|Working\.{0,3}$|Loading\.{0,3}$|"
    r"Generating\.{0,3}$|Running command\.{0,3}$)"
)
_ACTIVE_BG_TASK_RE = re.compile(
    r"(?:[●○]\s*\[\d{2}:\d{2}:\d{2}\][^\n]*\brunning\b|\b[1-9]\d*\s+task\(s\)\s*·\s*/tasks\b)",
    re.IGNORECASE,
)
_ZERO_BG_TASK_STATUS_RE = re.compile(
    r"(?:Gemini|Claude|GPT)[^\n·]*·\s*(?:low|medium|high|xhigh|max)\s*(?=\n|$)",
    re.IGNORECASE,
)
_BUSY_SPINNER_RE = re.compile(
    r"(?:esc to cancel|(?:[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷]\s*)?\b(?:Working|Loading|Generating|Running command|Reading file)\.{3})"
)
_CHILD_WORKLOAD_RE = re.compile(
    r"(?:\b(?:make|pytest|mypy|duckdb|tee|git|rm|cp|find|sleep)\b|main\.py|tools/)"
)
_PARTIAL_THOUGHT_RE = re.compile(r"^(?:(?:○\s*)?(?:Th)?ought for\s+)?(\d+(?:\.\d+)?[ms](?:\s+\d+s)?\s*\(.+)$")
_MILESTONE_RE = re.compile(r"^(?:[○▸]\s*Thought\b|[●✦]\s*(?:Ran|Explored|Edited|Created|Wrote)\b)")
_STRUCT_MD_RE = re.compile(r"^(?:###?\s+|──────|[•*-]\s+\S|\d+\.\s+\S|[┌├└│|]|make\s+|git\s+|Executed\b)")


class NightPtyFilterMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal PTY ANSI cleaner and live TUI redraw deduplicator mixin."""

    @staticmethod
    def clean_ansi(raw_text: str) -> str:
        """Convert cursor-positioning CSI jumps to newlines, strip OSC/CSI/orphan sequences, and normalize newlines."""
        no_id = _OSC_RE.sub("", _TERM_ID_RE.sub("", raw_text))
        with_cursor_nl = _CURSOR_MOVE_RE.sub("\n", no_id)
        no_csi = _CSI_RE.sub("", with_cursor_nl)
        no_orphan = _ORPHAN_CSI_RE.sub("", no_csi.replace("\r\n", "\n").replace("\r", "\n"))
        return _CTRL_RE.sub("", no_orphan)

    @staticmethod
    def has_active_background_or_child_task(tail: str, root_pid: Optional[int] = None) -> bool:
        """Detect active background tasks via OS /proc child tree inspection and stateful multi-frame TUI tracking."""
        if root_pid is not None and root_pid > 0:
            proc_root = Path("/proc")
            if proc_root.is_dir():
                children_map: Dict[int, List[int]] = {}
                for p in proc_root.iterdir():
                    if not p.name.isdigit():
                        continue
                    try:
                        stat_txt = (p / "stat").read_text(encoding="utf-8", errors="ignore")
                        rpar = stat_txt.rfind(")")
                        if rpar > 0:
                            fields = stat_txt[rpar + 2 :].split()
                            if len(fields) >= 2 and fields[0] != "Z":
                                children_map.setdefault(int(fields[1]), []).append(int(p.name))
                    except (OSError, ValueError, IndexError):
                        continue
                queue = list(children_map.get(root_pid, []))
                visited: Set[int] = set()
                self_pid = os.getpid()
                while queue:
                    cpid = queue.pop(0)
                    if cpid in visited or cpid == self_pid:
                        continue
                    visited.add(cpid)
                    queue.extend(children_map.get(cpid, []))
                    try:
                        cmdline = (proc_root / str(cpid) / "cmdline").read_text(encoding="utf-8", errors="ignore").replace("\x00", " ").strip()
                    except OSError:
                        continue
                    if cmdline and _CHILD_WORKLOAD_RE.search(cmdline):
                        return True
        if not tail:
            return False
        sc_pos = tail.rfind("? for shortcuts")
        p_pos = tail.rfind("\n>", 0, sc_pos) if sc_pos >= 0 else tail.rfind("\n>")
        dock_slice = (
            tail[p_pos:] if p_pos >= 0 else (tail[max(0, sc_pos - 450) :] if sc_pos >= 0 else "\n".join(tail.splitlines()[-8:]))
        )
        if _ACTIVE_BG_TASK_RE.search(dock_slice):
            return True
        last_bg_end = max((m.end() for m in _ACTIVE_BG_TASK_RE.finditer(tail)), default=-1)
        if last_bg_end >= 0:
            after_bg = tail[last_bg_end:]
            if _ZERO_BG_TASK_STATUS_RE.search(after_bg):
                return False
            if not re.search(r"(?:Gemini|Claude|GPT)", tail, re.IGNORECASE) and re.search(r"[●○✦]\s*Ran\b", after_bg):
                return False
            return True
        return False

    @staticmethod
    def is_turn_or_prompt_ready(
        tail: str,
        elapsed: float,
        wait_usage_quota: bool = False,
        wait_full_silence: bool = False,
        root_pid: Optional[int] = None,
    ) -> bool:
        """Evaluate whether the PTY stream has reached a ready prompt or quota table state with zero active background tasks."""
        if not tail:
            return False
        if wait_usage_quota:
            return any(k in tail for k in ("Limit Remaining", "Quota:", "Quota available")) or elapsed >= 4.0
        if wait_full_silence:
            return True
        if NightPtyFilterMixin.has_active_background_or_child_task(tail, root_pid=root_pid):
            return False
        sc_pos = tail.rfind("? for shortcuts")
        busy_pos = max((m.start() for m in _BUSY_SPINNER_RE.finditer(tail)), default=-1)
        if busy_pos >= 0:
            return sc_pos > busy_pos
        return (
            sc_pos >= 0
            or tail.endswith((">", "❯"))
            or any(">" in ln or "❯" in ln for ln in tail.splitlines()[-4:])
        )

    @staticmethod
    def extract_clean_turn_lines(
        acc_text: str,
        is_final: bool,
        seen: Set[str],
        prompt_norm: str = "",
    ) -> List[str]:
        """Extract deduplicated, spinner-free milestone and response lines in real time from TUI output."""
        out: List[str] = []
        raw_split = acc_text.splitlines(keepends=True)
        complete_lines = [ln for ln in raw_split if is_final or ln.endswith("\n")]
        segments: List[Tuple[List[str], bool]] = []
        cur: List[str] = []
        for raw_ln in complete_lines:
            ln = _ORPHAN_CSI_RE.sub("", raw_ln).rstrip()
            s = ln.strip()
            if _BRAILLE_RE.search(s) or "esc to cancel" in s or "? for shortcuts" in s:
                if cur:
                    segments.append((cur, True))
                    cur = []
            elif s:
                m_th = _PARTIAL_THOUGHT_RE.match(s)
                if m_th:
                    ln = f"○ Thought for {m_th.group(1)}"
                elif s.startswith(("Ran (", "Ran 2 ", "Ran 3 ", "Ran 4 ", "Ran 5 ", "Explored ", "Edited ")):
                    ln = f"● {s}"
                cur.append(ln)
        if cur:
            segments.append((cur, False))

        has_tui_spinners = any(hit for _, hit in segments)
        for seg_idx, (seg, hit_spinner) in enumerate(segments):
            for ln in seg:
                s = ln.strip()
                if _MILESTONE_RE.match(s):
                    clean_ms = re.sub(r"\s*\(ctrl\+o to expand\)", "", ln)
                    norm_ms = " ".join(clean_ms.split())
                    if norm_ms not in seen:
                        seen.add(norm_ms)
                        out.append(clean_ms)
            if has_tui_spinners and not is_final and not hit_spinner and seg_idx == len(segments) - 1:
                continue
            usable = seg[:-2] if (hit_spinner and not is_final and len(seg) > 2) else seg
            for ln in usable:
                s = ln.strip()
                if not s or _CHROME_RE.search(s) or _TRANSIENT_RE.match(s) or _MILESTONE_RE.match(s):
                    continue
                if s.endswith("...") and not _STRUCT_MD_RE.match(s):
                    continue
                norm_p = " ".join(s.lstrip(">•-* ").split())
                if prompt_norm and len(norm_p) >= 18 and norm_p in prompt_norm:
                    continue
                if has_tui_spinners and len(s) < 25 and not _STRUCT_MD_RE.match(s):
                    continue
                norm = " ".join(s.split())
                if norm and norm not in seen:
                    seen.add(norm)
                    out.append(ln)
        return out
