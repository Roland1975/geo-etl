# tools/mixins/batch_scheduler/mixin_agy_pty_filter.py
"""[ORCH-AGY-01] Orthogonal PTY ANSI cleaner and live TUI redraw deduplicator mixin."""

import os
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

_TERM_ID_RE = re.compile(r"\x1bP[^\x07\x1b]*(?:\x07|\x1b\\)|\^\[P>\|.*?\^\[\\|\x1b\[\?[0-9;]*c|\^\[\[\?[0-9;]*c", re.DOTALL)
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_VERT_MOVE_RE, _HORIZ_FWD_RE = re.compile(r"\x1b\[\d*(?:;\d*)?[HfABEF]"), re.compile(r"\x1b\[\d*[CG]")
_CSI_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_ORPHAN_CSI_RE = re.compile(r"8;id=[^;\s]*;file://[^\s\x1b]*|\d*;;|\[(?:\d+;)+\d*m|\[\d+[mX]|[\ufffa-\ufffd]")
_CTRL_RE, _CTRL_O_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"), re.compile(r"\s*\(ctrl\+o[^)\n]*\)?")
_BRAILLE_RE = re.compile(r"[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷]")
_CHROME_RE = re.compile(
    r"(?:esc to cancel|\? for shortcuts|└ Tip:|Tip:\s+To disable tips|Start your message with !|"
    r"toggle Show Tips|(?:Press\s+)?esc to interrupt|Use /fork to branch|external editor for long prompts|"
    r"Use /help to see all commands|Use /voice|View and review artifacts with /artifact|In request-review mode|"
    r"Press \? to see keyboard shortcuts|tasks to see background tasks|context to see what files|"
    r"Scroll · pgup/pgdown Page|Within each group, models share a weekly limit|consumed proportionally to the cost|"
    r"longer with shorter tasks or using|limit smooths out aggregate demand|across all users, while your weekly limit|"
    r"^\s*│tier\.$|Antigravity CLI|Google AI Ultra|Gemini 4 (?:Neon|Carbon|Argon|Hydrogen)|Gemini 3\.8 Flash|Introducing Gemini 4|Our best balance of intelligence|▄▀▀|▀▀▀|^─{15,}$|^>\s*$|^/app(?:/[^\s]*)?$|^\[Pasted text|"
    r"Models within this group:|CLAUDE AND GPT MODELS|Claude (?:Opus|Sonnet)\s+\d+(?:\.\d+)?|GPT-OSS\s+\d+B|"
    r"Press ctrl\+o to expand or collapse tool details\.|Use /model to switch between available models\.|"
    r"Press ctrl\+b to send a long task to the background\.|"
    r"\b\d+\s+task\(s\)\s*·\s*/tasks\b)"
)
_CLOSURE_MARKER_RE = re.compile(r"(?:===\s*RAPPORT DE CLÔTURE\s*===|\[TÉLÉMÉTRIE FIN\]|\[USAGE FIN\])")
_CLOSURE_FRAG_RE = re.compile(
    r"^(?:={1,3}\s*RAPPORT(?:\s+DE?(?:\s+CL(?:[ÔO](?:T(?:U(?:R(?:E)?)?)?)?)?)?)?(?:\s*={1,3})?|"
    r"RAPPORT\s+DE(?:\s+C(?:L(?:[ÔO](?:T(?:U(?:R(?:E)?)?)?)?)?)?)?(?:\s*={1,3})?|"
    r"(?:[A-Z]{1,7}\s+)?D?E\s+CL[ÔO](?:T(?:U(?:R(?:E)?)?)?)?(?:\s*={1,3})?|"
    r"(?:CL[ÔO]T|L[ÔO]T|CL[ÔO])(?:U(?:R(?:E)?)?)?(?:\s*={1,3})?)$"
)
_TRANSIENT_RE = re.compile(
    r"^(?:[○●✦]?\s*(?:Running|Using|Used|Thinking|Editing|Reading|Creating|Writing|Checking|Searching|Exploring|Analyzing|Waiting)\b|"
    r"[○●]\s*\[\d{2}:\d{2}:\d{2}\].*\brunning$|\(Analyzing\s+[^\n)]+\)|"
    r"(?:Th)?inking\.{0,3}\s*\(|…?\s*\d+\s+more actions|"
    r"\d+\s+(?:tools|files|commands)\s*\(|Reading file\.{0,3}$|Working\.{0,3}$|Loading\.{0,3}$|"
    r"Generating\.{0,3}$|Running command\.{0,3}$)"
)
_ACTIVE_BG_TASK_RE = re.compile(r"(?:[●○]\s*\[\d{2}:\d{2}:\d{2}\][^\n]*\brunning\b|\b[1-9]\d*\s+task\(s\)\s*·\s*/tasks\b)", re.IGNORECASE)
_ZERO_BG_TASK_STATUS_RE = re.compile(r"(?:Gemini|Claude|GPT)[^\n·]*·\s*(?:low|medium|high|xhigh|max)\s*(?=\n|$)", re.IGNORECASE)
_BUSY_SPINNER_RE = re.compile(r"(?:esc to cancel|(?:[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏⣾⣽⣻⢿⡿⣟⣯⣷]\s*)?\b(?:Working|Loading|Generating|Running command|Reading file)\.{3})")
_CHILD_WORKLOAD_RE = re.compile(r"(?:\b(?:make|pytest|mypy|duckdb|tee|git|rm|cp|find|sleep|python3?|docker|osmium|valhalla\w*|curl|bash|sh|tar|gzip|pigz|rsync|ogr2ogr)\b|main\.py|tools/)")
_PARTIAL_THOUGHT_RE = re.compile(r"^(?:(?:○\s*)?(?:Th)?ought for\s+)?(\d+(?:\.\d+)?[ms](?:\s+\d+s)?\s*\(.+)$")
_MILESTONE_RE = re.compile(r"^(?:[○▸]\s*Thought\b|[●✦]\s*(?:Ran|Explored|Edited|Created|Wrote|Checked)\b)")
_STRUCT_MD_RE = re.compile(r"^(?:###?\s+|──────|===|\[TÉLÉMÉTRIE|[•*-]\s+\S|\d+\.\s+\S|[┌├└│|]|make\s+|git\s+|Executed\b)")
_UNBULLETED_MILESTONE_RE = re.compile(r"^(?:Ran\s+(?:\d+\s+|\()|(?:Explored|Edited|Created|Wrote|Checked)\s+)")
_BROKEN_SEP_RE, _NORM_PREFIX_RE, _NORM_CHARS_RE = re.compile(r"^[\s─┼┬┴│|-]+$"), re.compile(r"^[\s│─┼┬┴•●○✦▸*#-]+"), re.compile(r"[\s│─┼┬┴]+")


class AgyPtyFilterMixin:
    """[ORCH-AGY-01] Orthogonal PTY ANSI cleaner and live TUI redraw deduplicator mixin."""

    @staticmethod
    def clean_ansi(raw_text: str) -> str:
        """[ORCH-AGY-01] Convert vertical cursor jumps to newlines, horizontal jumps/tabs to spaces, and strip OSC/CSI sequences."""
        no_id = _OSC_RE.sub("", _TERM_ID_RE.sub("", raw_text))
        with_cursor = _HORIZ_FWD_RE.sub(" ", _VERT_MOVE_RE.sub("\n", no_id))
        no_csi = _CSI_RE.sub("", with_cursor)
        no_orphan = _ORPHAN_CSI_RE.sub("", no_csi.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))
        return _CTRL_RE.sub("", no_orphan)

    @staticmethod
    def has_active_background_or_child_task(tail: str, root_pid: Optional[int] = None) -> bool:
        """[ORCH-AGY-01] Detect active background tasks via OS /proc child tree inspection and stateful multi-frame TUI tracking."""
        if root_pid is not None and root_pid > 0 and (proc_root := Path("/proc")).is_dir():
            children_map: Dict[int, List[int]] = {}
            for p in proc_root.iterdir():
                if p.name.isdigit():
                    try:
                        st = (p / "stat").read_text(encoding="utf-8", errors="ignore")
                        if (rpar := st.rfind(")")) > 0 and len(flds := st[rpar + 2 :].split()) >= 2 and flds[0] != "Z":
                            children_map.setdefault(int(flds[1]), []).append(int(p.name))
                    except (OSError, ValueError, IndexError):
                        continue
            queue, visited, self_pid = list(children_map.get(root_pid, [])), set(), os.getpid()
            while queue:
                if (cpid := queue.pop(0)) in visited or cpid == self_pid:
                    continue
                visited.add(cpid)
                queue.extend(children_map.get(cpid, []))
                try:
                    cmdline = (proc_root / str(cpid) / "cmdline").read_text(encoding="utf-8", errors="ignore").replace("\x00", " ").strip()
                    if cmdline and _CHILD_WORKLOAD_RE.search(cmdline):
                        return True
                except OSError:
                    continue
        if not tail:
            return False
        sc_pos = tail.rfind("? for shortcuts")
        p_pos = tail.rfind("\n>", 0, sc_pos) if sc_pos >= 0 else tail.rfind("\n>")
        dock_slice = tail[p_pos:] if p_pos >= 0 else (tail[max(0, sc_pos - 450) :] if sc_pos >= 0 else "\n".join(tail.splitlines()[-8:]))
        if _ACTIVE_BG_TASK_RE.search(dock_slice):
            return True
        if (last_bg_end := max((m.end() for m in _ACTIVE_BG_TASK_RE.finditer(tail)), default=-1)) >= 0:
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
        skip_proc_check: bool = False,
    ) -> bool:
        """[ORCH-AGY-01] Evaluate whether the PTY stream has reached a ready prompt or quota table state with zero active background tasks."""
        if not tail:
            return False
        if wait_usage_quota:
            return any(k in tail for k in ("Limit Remaining", "Quota:", "Quota available")) or elapsed >= 4.0
        if wait_full_silence:
            return True
        if not skip_proc_check and AgyPtyFilterMixin.has_active_background_or_child_task(tail, root_pid=root_pid):
            return False
        sc_pos = tail.rfind("? for shortcuts")
        if (busy_pos := max((m.start() for m in _BUSY_SPINNER_RE.finditer(tail)), default=-1)) >= 0:
            return sc_pos > busy_pos
        return sc_pos >= 0 or tail.endswith((">", "❯")) or any(">" in ln or "❯" in ln for ln in tail.splitlines()[-4:])

    @staticmethod
    def extract_clean_turn_lines(
        acc_text: str,
        is_final: bool,
        seen: Set[str],
        prompt_norm: str = "",
    ) -> List[str]:
        """[ORCH-AGY-01] Extract deduplicated, spinner-free milestone and response lines from TUI output."""
        out: List[str] = []
        complete_lines = [ln for ln in acc_text.splitlines(keepends=True) if is_final or ln.endswith("\n")]
        segments: List[Tuple[List[str], bool]] = []
        cur: List[str] = []
        has_tui_spinners = False
        for raw_ln in complete_lines:
            ln = _CTRL_O_RE.sub("", _ORPHAN_CSI_RE.sub("", raw_ln)).rstrip()
            s = ln.strip()
            is_spinner = bool(_BRAILLE_RE.search(s) or "esc to cancel" in s)
            if is_spinner or "? for shortcuts" in s:
                has_tui_spinners = True
                if cur:
                    segments.append((cur, is_spinner))
                    cur = []
            elif s:
                if m_th := _PARTIAL_THOUGHT_RE.match(s):
                    ln = f"○ Thought for {m_th.group(1)}"
                elif _UNBULLETED_MILESTONE_RE.match(s):
                    ln = f"● {s}"
                cur.append(ln)
        if cur:
            segments.append((cur, False))
        sorted_ms = sorted({" ".join(ln.split()) for seg, _ in segments for ln in seg if _MILESTONE_RE.match(ln.strip())})
        prefix_ms = {sorted_ms[i] for i in range(len(sorted_ms) - 1) if sorted_ms[i + 1].startswith(sorted_ms[i])}
        for seg, _ in segments:
            for ln in seg:
                s = ln.strip()
                if _MILESTONE_RE.match(s):
                    norm_ms = " ".join(ln.split())
                    if norm_ms in ("● Ran", "✦ Ran", "○ Thought", "▸ Thought") or s.count("(") != s.count(")") or s.endswith("..."):
                        continue
                    if norm_ms in prefix_ms:
                        continue
                    if norm_ms not in seen:
                        seen.add(norm_ms)
                        out.append(ln)
        if not is_final:
            return out
        cands: List[str] = []
        for seg, interrupted in segments:
            last_idx = len(seg) - 1
            for seg_idx, ln in enumerate(seg):
                s = ln.strip()
                if not s or not s.strip("│| \t") or _CHROME_RE.search(s) or _TRANSIENT_RE.match(s) or _MILESTONE_RE.match(s):
                    continue
                if _BROKEN_SEP_RE.match(s) and not ((s.startswith(("┌", "├", "└")) and s.endswith(("┐", "┤", "┘"))) or (s.startswith("|") and s.endswith("|"))):
                    continue
                if (s.endswith("...") and not _STRUCT_MD_RE.match(s)) or ("(file:" in s and ")" not in s.split("(file:", 1)[1]):
                    continue
                if s.count("[") != s.count("]") or (s.count("`") % 2 == 1 and not s.startswith("```")):
                    continue
                is_closure = bool(_CLOSURE_MARKER_RE.search(s) or _CLOSURE_FRAG_RE.match(s))
                if not is_closure and interrupted and seg_idx == last_idx:
                    continue
                norm_p = " ".join(s.lstrip(">•-* ").split())
                if not is_closure and ((prompt_norm and len(norm_p) >= 18 and norm_p in prompt_norm) or (has_tui_spinners and ((len(s) < 25 and not _STRUCT_MD_RE.match(s)) or (_STRUCT_MD_RE.match(s) and sum(ch.isalnum() for ch in s) < 4)))):
                    continue
                cands.append(ln)
        norm_keys = [_NORM_PREFIX_RE.sub("", _NORM_CHARS_RE.sub(" ", c)).strip() for c in cands]
        ms_nk = {_NORM_PREFIX_RE.sub("", _NORM_CHARS_RE.sub(" ", m)).strip() for m in sorted_ms}
        unique_nk = {k for k in (*norm_keys, *ms_nk) if len(k) >= 4 and any(ch.isalnum() for ch in k)}
        sorted_nk, sorted_rev = sorted(unique_nk), sorted(k[::-1] for k in unique_nk)
        sub_nk = (
            {sorted_nk[i] for i in range(len(sorted_nk) - 1) if sorted_nk[i + 1].startswith(sorted_nk[i])}
            | {sorted_rev[i][::-1] for i in range(len(sorted_rev) - 1) if sorted_rev[i + 1].startswith(sorted_rev[i])}
        )
        for idx, ln in enumerate(cands):
            nk, norm = norm_keys[idx], " ".join(ln.strip().split())
            if not _CLOSURE_MARKER_RE.search(ln) and nk in sub_nk:
                continue
            if norm and norm not in seen:
                seen.add(norm)
                out.append(ln)
        return out
