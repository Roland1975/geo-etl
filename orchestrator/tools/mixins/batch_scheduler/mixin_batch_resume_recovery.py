# tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py
"""[ORCH-BATCH-01] Worker-level bounded auto-resume eligibility and KV-safe resume context mixin."""

import hashlib, json, math, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple
import pyarrow.parquet as pq

from config.settings import CONFIG
from tools.agy_run_helpers import redact_aws_secrets
from tools.base_tool import now_brussels
from tools.batch_heal_helpers import read_fresh_target_error_report, resolve_batch_target_root

AUTO_RESUME_ACTIVE_ENV = "BATCH_AUTO_RESUME_ACTIVE"
RESUME_CONTEXT_FILENAME = "resume_context.md"
MAX_AUTO_RESUME_ENV = "AGY_MAX_AUTO_RESUME"
FATAL_SIGNAL_EXIT_CODES: FrozenSet[int] = frozenset({-15, 130, 137, 143})
SELF_HEAL_EVENTS_FILENAME = "self_heal_events.jsonl"
TIMEOUT_TOKENS: Tuple[str, ...] = (
    "timeouterror", "timeoutexpired", "timed out after", "max_timeout_sec", "idle_timeout_sec",
    "global phase timeout", "non-startup phase timeout", "of inactivity waiting for prompt",
)
_MAX_RESUME_CONTEXT_CHARS = 2500
_MAX_ERROR_EXCERPT_CHARS = 1500
_MAX_GIT_LINES = 20
_QUOTA_EXHAUSTED_TOKENS = ("weekly limit remaining 0%", "quota exhausted", "quota: 0%", "rate limit exceeded", "insufficient quota")
_VOLATILE_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?\b")
_VOLATILE_PID_RE = re.compile(r"\bpid[=:\s]+\d+\b", re.IGNORECASE)
_MODE_RULES = (
    (re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*WRITE_COMMIT\b", re.MULTILINE), "WRITE_COMMIT"),
    (re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*READ_ONLY_PLAN\b", re.MULTILINE), "READ_ONLY_PLAN"),
    (re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*READ_ONLY\b", re.MULTILINE), "READ_ONLY"),
)


class BatchResumeRecoveryMixin:
    """[ORCH-BATCH-01] Orthogonal Layer-3 auto-resume guard and KV-safe resume context builder."""

    @staticmethod
    def resolve_auto_resume_max_attempts(override: Optional[int] = None, config: Optional[Mapping[str, Any]] = None, ignore_env: bool = False) -> int:
        """[ORCH-BATCH-01] Resolve bounded worker auto-resume budget with strict precedence: override > AGY_MAX_AUTO_RESUME > INI."""
        raw: Any
        env_raw = "" if ignore_env else os.environ.get(MAX_AUTO_RESUME_ENV, "").strip()
        if override is not None: raw, source = override, "CLI/argument override"
        elif env_raw: raw, source = env_raw, f"env '{MAX_AUTO_RESUME_ENV}'"
        else:
            settings_map: Mapping[str, Any] = CONFIG if config is None else config
            try: raw, source = settings_map["batch.max_auto_resume"], "INI 'batch.max_auto_resume'"
            except KeyError as exc: raise KeyError("[ORCH-BATCH-01] Missing required configuration key 'batch.max_auto_resume'.") from exc
        if isinstance(raw, bool): raise ValueError(f"[ORCH-BATCH-01] max_auto_resume must be a non-negative integer ({source}), got bool {raw!r}.")
        if isinstance(raw, float):
            if not math.isfinite(raw) or not raw.is_integer(): raise ValueError(f"[ORCH-BATCH-01] max_auto_resume must be an exact integer ({source}), got float {raw!r}.")
            val = int(raw)
        elif isinstance(raw, int): val = raw
        elif isinstance(raw, str):
            try: val = int(raw.strip())
            except ValueError as exc: raise ValueError(f"[ORCH-BATCH-01] max_auto_resume must be a non-negative integer ({source}), got {raw!r}.") from exc
        else: raise ValueError(f"[ORCH-BATCH-01] max_auto_resume must be a non-negative integer ({source}), got {raw!r}.")
        if val < 0: raise ValueError(f"[ORCH-BATCH-01] max_auto_resume must be >= 0 ({source}), got {val}.")
        return val

    def evaluate_auto_resume_eligibility(self: Any, batch_dir: Path, q_row: Mapping[str, Any], exit_code: int, error_reason: str = "", attempt_count: int = 0, prev_signature: Optional[str] = None, max_attempts_override: Optional[int] = None) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Evaluate ordered Fail-Fast guards and SHA-256 duplicate-failure stop before allowing worker auto-resume."""
        repo_root: Path = getattr(self, "repo_root", getattr(self, "root_dir", Path(".")))
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        max_attempts = self.resolve_auto_resume_max_attempts(override=max_attempts_override, config=getattr(self, "config", None))
        seq, step_dir = "01", None
        if (st_p := bdir / "batch_state.parquet").is_file():
            try:
                s_rows = pq.read_table(st_p).to_pylist()
                tgt_s = next((r for r in s_rows if str(r.get("status") or "") != "DONE"), s_rows[-1] if s_rows else None)
                if isinstance(tgt_s, dict):
                    seq = str(tgt_s.get("seq") or "01")
                    cand = bdir / f"{seq}__{tgt_s.get('source_id', '')}_{tgt_s.get('slug', '')}"
                    step_dir = cand if cand.is_dir() else next((d for d in sorted(bdir.glob(f"{seq}__*")) if d.is_dir()), None)
            except (OSError, ValueError): step_dir = None
        if step_dir is None and bdir.is_dir():
            step_dir = next((d for d in sorted(bdir.glob("*__*")) if d.is_dir()), None)
            if step_dir is not None: seq = step_dir.name.split("__", 1)[0] or "01"
        mode_txts = [p.read_text(encoding="utf-8", errors="replace") for p in ((step_dir / "draft.md", step_dir / "prompt_initio.txt") if step_dir is not None else ()) if p.is_file()]
        mode = next((m_name for txt in mode_txts for rx, m_name in _MODE_RULES if rx.search(txt)), "WRITE_COMMIT")
        log_order = ("inv_thinking.log", "run_thinking.log") if mode in ("READ_ONLY", "READ_ONLY_PLAN") else ("run_thinking.log", "inv_thinking.log")
        diag_parts: List[str] = []
        if (dq_p := bdir / "dequeue_error.md").is_file() and (dq_t := dq_p.read_text(encoding="utf-8", errors="replace").strip()):
            diag_parts.append(dq_t[:_MAX_ERROR_EXCERPT_CHARS])
        for lp in (*([step_dir / fn for fn in log_order] if step_dir is not None else []), bdir / "batch_master.log"):
            if lp.is_file() and (body := lp.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()):
                diag_parts.append(body[-_MAX_ERROR_EXCERPT_CHARS:])
        last_ev: Dict[str, Any] = {}
        if (ev_p := bdir / SELF_HEAL_EVENTS_FILENAME).is_file():
            for raw_ln in reversed(ev_p.read_text(encoding="utf-8", errors="replace").splitlines()):
                if not raw_ln.strip(): continue
                try:
                    if isinstance((parsed := json.loads(raw_ln)), dict): last_ev = parsed; break
                except json.JSONDecodeError: continue
        t_root = resolve_batch_target_root(bdir, q_row, repo_root, getattr(self, "resolve_target_spec", None), getattr(self, "orchestrator_root", None))
        if (qa_t := read_fresh_target_error_report(t_root, bdir, q_row=q_row)):
            diag_parts.append(qa_t[:_MAX_ERROR_EXCERPT_CHARS])
        last_ev_reason, err_r = str(last_ev.get("reason") or "").strip(), (error_reason or str(q_row.get("error_reason") or "")).strip()
        diag_txt = "\n".join(p for p in (*diag_parts, last_ev_reason, err_r) if p)
        low_diag, code = diag_txt.lower(), int(exit_code)
        norm_excerpt = re.sub(r"\s+", " ", _VOLATILE_PID_RE.sub("pid=<PID>", _VOLATILE_TS_RE.sub("<TS>", diag_txt))).strip()[-_MAX_ERROR_EXCERPT_CHARS:]
        failure_signature = hashlib.sha256(f"{seq}|{code}|{norm_excerpt}".encode("utf-8")).hexdigest()
        ro_git_dirty = False
        if mode in ("READ_ONLY", "READ_ONLY_PLAN"):
            try:
                g_res = subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)
                ro_git_dirty = bool(g_res.returncode == 0 and g_res.stdout.strip())
            except OSError: ro_git_dirty = False
        eligible, reason, verdict = True, "worker_auto_resume_eligible", "RETRY"
        if os.environ.get(AUTO_RESUME_ACTIVE_ENV, "").strip() == "1": eligible, reason, verdict = False, "auto_resume_recursion_guard", "FATAL"
        elif max_attempts <= 0: eligible, reason, verdict = False, "auto_resume_disabled", "FATAL"
        elif code in FATAL_SIGNAL_EXIT_CODES: eligible, reason, verdict = False, f"fatal_signal_{code}", "FATAL"
        elif err_r == "stopped_by_user": eligible, reason, verdict = False, "stopped_by_user", "FATAL"
        elif err_r == "read_only_git_dirty" or any(tok in low_diag for tok in ("read_only_git_dirty", "read_only_plan_confinement_breach", "read_only mission mutated workspace")) or (mode in ("READ_ONLY", "READ_ONLY_PLAN") and ro_git_dirty):
            eligible, reason, verdict = False, "read_only_git_dirty", "FATAL"
        elif err_r == "git_dirty" or "git working tree is not clean" in low_diag: eligible, reason, verdict = False, "git_dirty", "FATAL"
        elif "max_spawn_depth" in low_diag or "max_spawn_depth" in last_ev_reason.lower(): eligible, reason, verdict = False, "max_spawn_depth_exceeded", "FATAL"
        elif ("pty_startup_stall" not in low_diag and any(tok in low_diag for tok in TIMEOUT_TOKENS)) or last_ev_reason.lower() == "phase_timeout":
            eligible, reason, verdict = False, "phase_timeout", "FATAL"
        elif any(tok in low_diag for tok in _QUOTA_EXHAUSTED_TOKENS): eligible, reason, verdict = False, "quota_exhausted", "FATAL"
        elif prev_signature and failure_signature == prev_signature: eligible, reason, verdict = False, "duplicate_failure_signature", "SAME_ERROR_STOP"
        elif int(attempt_count) >= max_attempts: eligible, reason, verdict = False, "auto_resume_quota_exhausted", "EXHAUSTED"
        return {"eligible": eligible, "reason": reason, "verdict": verdict, "seq": seq, "mode": mode, "exit_code": code, "attempt_count": int(attempt_count), "max_attempts": max_attempts, "failure_signature": failure_signature}

    def prepare_resume_context(self: Any, batch_dir: Path, q_row: Mapping[str, Any], attempt_label: str = "resume", exit_code: int = 1, error_reason: str = "") -> Optional[Path]:
        """[ORCH-BATCH-01] Atomically write bounded (<= 2500 chars) resume_context.md into the active step directory before log truncation."""
        repo_root: Path = getattr(self, "repo_root", getattr(self, "root_dir", Path(".")))
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        seq, step_dir = "01", None
        if (st_p := bdir / "batch_state.parquet").is_file():
            try:
                s_rows = pq.read_table(st_p).to_pylist()
                tgt_s = next((r for r in s_rows if str(r.get("status") or "") != "DONE"), None)
                if isinstance(tgt_s, dict):
                    seq = str(tgt_s.get("seq") or "01")
                    cand = bdir / f"{seq}__{tgt_s.get('source_id', '')}_{tgt_s.get('slug', '')}"
                    step_dir = cand if cand.is_dir() else next((d for d in sorted(bdir.glob(f"{seq}__*")) if d.is_dir()), None)
            except (OSError, ValueError): step_dir = None
        if step_dir is None and bdir.is_dir():
            step_dir = next((d for d in sorted(bdir.glob("*__*")) if d.is_dir()), None)
            if step_dir is not None: seq = step_dir.name.split("__", 1)[0] or "01"
        if step_dir is None or not step_dir.is_dir(): return None
        mode_txts = [p.read_text(encoding="utf-8", errors="replace") for p in (step_dir / "draft.md", step_dir / "prompt_initio.txt") if p.is_file()]
        mode = next((m_name for txt in mode_txts for rx, m_name in _MODE_RULES if rx.search(txt)), "WRITE_COMMIT")
        batch_id, lot_lbl = str(q_row.get("batch_id") or bdir.name), f"lot{int(q_row.get('lot') or 0)}.{int(q_row.get('lot_minor') or 0)}"
        err_r = (error_reason or str(q_row.get("error_reason") or "")).strip() or "unknown"
        parsed_evs: List[Dict[str, Any]] = []
        if (ev_p := bdir / SELF_HEAL_EVENTS_FILENAME).is_file():
            for raw_ln in ev_p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not raw_ln.strip(): continue
                try:
                    if isinstance((ev := json.loads(raw_ln)), dict): parsed_evs.append(ev)
                except json.JSONDecodeError: continue
        ev_lines = [f"- T{ev.get('tier', 0)} {ev.get('phase', '')}: reason={ev.get('reason', '')} verdict={ev.get('verdict', '')} ({ev.get('duration_s', 0)}s)" for ev in parsed_evs[-5:]]
        git_lines: List[str] = []
        for g_cmd in (["git", "status", "--short"], ["git", "diff", "--stat"]):
            try:
                g_out = subprocess.run(g_cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)
                if g_out.returncode == 0 and g_out.stdout.strip(): git_lines.extend(ln.rstrip() for ln in g_out.stdout.splitlines() if ln.strip())
            except OSError: break
        git_block = "\n".join(git_lines[:_MAX_GIT_LINES]) if git_lines else "(clean or non-git workspace)"
        log_order = ("inv_thinking.log", "run_thinking.log") if mode in ("READ_ONLY", "READ_ONLY_PLAN") else ("run_thinking.log", "inv_thinking.log")
        err_chunks: List[str] = []
        if (dq_p := bdir / "dequeue_error.md").is_file() and (dq_t := dq_p.read_text(encoding="utf-8", errors="replace").strip()):
            err_chunks.append(f"[dequeue_error.md]\n{dq_t[:_MAX_ERROR_EXCERPT_CHARS]}")
        if (mst_p := bdir / "batch_master.log").is_file() and (mst_t := mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()):
            err_chunks.append(f"[batch_master.log]\n{mst_t[-_MAX_ERROR_EXCERPT_CHARS:]}")
        for lp in (step_dir / fn for fn in log_order):
            if lp.is_file() and (tail := lp.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()):
                err_chunks.append(f"[{lp.name}]\n{tail[-_MAX_ERROR_EXCERPT_CHARS:]}"); break
        if not err_chunks and ev_lines:
            err_chunks.append("[self_heal_events.jsonl]\n" + "\n".join(ev_lines))
        t_root = resolve_batch_target_root(bdir, q_row, repo_root, getattr(self, "resolve_target_spec", None), getattr(self, "orchestrator_root", None))
        if (qa_t := read_fresh_target_error_report(t_root, bdir, q_row=q_row)):
            err_chunks.append(f"[tmp/last_error_report.txt]\n{qa_t[:_MAX_ERROR_EXCERPT_CHARS]}")
        raw_excerpt = redact_aws_secrets("\n".join(err_chunks).strip())[:_MAX_ERROR_EXCERPT_CHARS]
        directives = ["- Diagnose the failure below before editing; prefer a targeted in-place direct fix.", "- If out of scope, enqueue a corrective lot via `make batch-plan ids=\"...\" head=1` or `after=...`.", "- Never bypass QA/SSOT tollgates (`sync_headers`, `make tree`, `make budget`, `make check-q`)."]
        if mode in ("READ_ONLY", "READ_ONLY_PLAN"): directives.append(f"- STRICT {mode} CONFINEMENT: zero tracked-file mutations (`git status --porcelain` MUST stay empty).")
        header = redact_aws_secrets(f"## [RESUME CONTEXT — {attempt_label}]\n- batch_id={batch_id} | lot={lot_lbl} | seq={seq} | status={q_row.get('status', 'UNKNOWN')} | exit_code={int(exit_code)} | error_reason={err_r} | mode={mode} | ts={now_brussels().strftime('%Y-%m-%d %H:%M:%S')}\n### Recent Self-Heal Events\n" + ("\n".join(ev_lines) if ev_lines else "- none") + f"\n### Git Workspace\n{git_block}\n")
        footer, err_hdr = "\n### Recovery Directives\n" + "\n".join(directives) + "\n", "### Failure Excerpt\n"
        avail = max(0, _MAX_RESUME_CONTEXT_CHARS - len(header) - len(footer) - len(err_hdr))
        body_excerpt = (raw_excerpt[: max(0, avail - 15)] + "\n...[truncated]") if len(raw_excerpt) > avail else raw_excerpt
        content = redact_aws_secrets(header + err_hdr + (body_excerpt or "(no error excerpt)") + footer)[:_MAX_RESUME_CONTEXT_CHARS]
        out_p, tmp_p = step_dir / RESUME_CONTEXT_FILENAME, step_dir / f".{RESUME_CONTEXT_FILENAME}.tmp.{os.getpid()}"
        tmp_p.write_text(content, encoding="utf-8"); os.replace(tmp_p, out_p)
        return out_p

    @staticmethod
    def clear_resume_contexts(batch_dir: Path) -> int:
        """[ORCH-BATCH-01] Delete resume_context.md and temporary staging files across batch_dir and step directories."""
        if not batch_dir.is_dir(): return 0
        removed = 0
        for d in [batch_dir, *(sd for sd in sorted(batch_dir.glob("*__*")) if sd.is_dir())]:
            for cand in [d / RESUME_CONTEXT_FILENAME, *d.glob(f".{RESUME_CONTEXT_FILENAME}.tmp.*")]:
                if cand.is_file(): cand.unlink(missing_ok=True); removed += 1
        return removed
