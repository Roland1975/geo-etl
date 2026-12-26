# tools/batch_heal_helpers.py
"""[ORCH-BATCH-01] Pure helpers for bounded self-healing passes, target-isolated diagnostics, and failure_diagnosis.json."""

from datetime import datetime
import json, os, subprocess
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Set, Tuple
from tools.base_tool import BRUSSELS_TZ, atomic_write_json, now_brussels
from tools.batch_status_helpers import infer_batch_target, safe_load_yaml_dict

FAILURE_DIAGNOSIS_FILENAME, _MAX_DIAG_EXCERPT_CHARS = "failure_diagnosis.json", 1500
_DEQUEUE_SUBTYPE_CODES: FrozenSet[str] = frozenset({"om_lint_failed_at_dequeue", "missing_mission_at_dequeue", "mission_path_drift_at_dequeue", "om_targets_failed_at_dequeue", "target_resolution_failed_at_dequeue", "materialize_failed", "preflight_failed_at_dequeue"})
_RO_BREACH_TOKS: Tuple[str, ...] = ("read_only_git_dirty", "read_only_plan_confinement_breach", "read_only mission mutated workspace")
_QUOTA_TOKS: Tuple[str, ...] = ("weekly limit remaining 0%", "quota exhausted", "quota: 0%", "rate limit exceeded", "insufficient quota")
_TIMEOUT_TOKS: Tuple[str, ...] = ("timeouterror", "timeoutexpired", "timed out after", "max_timeout_sec", "idle_timeout_sec", "global phase timeout", "non-startup phase timeout", "of inactivity waiting for prompt", "phase_timeout")

def check_git_porcelain_dirty(repo_root: Path) -> List[str]:
    """[ORCH-BATCH-01] Returns up to 10 non-empty git status --porcelain entries, or [] when clean."""
    proc = subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()][:10] if (proc.returncode == 0 and proc.stdout.strip()) else []

def has_prior_tier1_spawn_event(batch_dir: Path, seq: str) -> bool:
    """[ORCH-BATCH-01] Checks whether the latest spawn self-heal event for seq was already Tier-1."""
    from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_EVENTS_FILENAME
    ev_path = batch_dir / SELF_HEAL_EVENTS_FILENAME
    if not ev_path.is_file(): return False
    for raw_ln in reversed(ev_path.read_text(encoding="utf-8", errors="replace").splitlines()):
        if not raw_ln.strip(): continue
        try: ev_d = json.loads(raw_ln)
        except json.JSONDecodeError: continue
        if isinstance(ev_d, dict) and str(ev_d.get("seq") or "") == str(seq) and str(ev_d.get("phase") or "").strip().lower() == "spawn":
            return int(ev_d.get("tier") or 0) == 1
    return False

def format_timeout_log(exc: BaseException, label: str, timeout_sec: float) -> str:
    """[ORCH-BATCH-01] Formats and redacts a timeout exception log payload for a self-heal pass."""
    from tools.agy_run import redact_aws_secrets
    parts: List[str] = [raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw) for attr in ("stdout", "stderr") if (raw := getattr(exc, attr, None))]
    parts.append(f"{exc}\n[ORCH-BATCH-01] {label} timed out after {timeout_sec:.1f}s.\n")
    return redact_aws_secrets("\n".join(parts))

def lint_mission_report(target_root: Path, ssot_dir: Optional[Path], orch_root: Path, repo_root: Path, rel_path: str, rep_target: Path) -> List[str]:
    """[ORCH-BATCH-01] Lints a mission file using a lazy local OmManagerTool import (zero cycle)."""
    from tools.om_manager import OmManagerTool
    return OmManagerTool(root_dir=target_root, ssot_dir=ssot_dir, orchestrator_root=orch_root, repo_root=repo_root).lint_mission_text(rel_path, rep_target.read_text(encoding="utf-8", errors="replace"), preflight=False)

def run_target_qa_cmd(cmd: str, target_root: Path, target_pythonpath: Path, target_container: str = "") -> subprocess.CompletedProcess[str]:
    """[ORCH-BATCH-01] Executes a declarative target QA command in host shell or target container with AWS isolation."""
    from tools.agy_run import build_isolated_agy_env
    from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
    if target_container: return AgyDockerExecMixin.run_container_command(target_container, cmd, workdir="/app")
    return subprocess.run(["sh", "-c", cmd], cwd=str(target_root), env=build_isolated_agy_env(root_dir=target_pythonpath), capture_output=True, text=True, check=False)

def resolve_batch_started_epoch(bdir: Path, q_row: Optional[Mapping[str, Any]] = None, p_doc: Any = None) -> float:
    """[ORCH-BATCH-01] Resolves Brussels epoch start timestamp from q_row.started_at, plan.created_at, or plan mtime."""
    plan_p = bdir / "batch_plan.yaml"
    plan_map: Mapping[str, Any] = p_doc if isinstance(p_doc, Mapping) else safe_load_yaml_dict(plan_p)
    for raw_ts in (q_row.get("started_at") if isinstance(q_row, Mapping) else "", plan_map.get("created_at", "")):
        if (ts_s := str(raw_ts or "").strip()):
            try: return datetime.strptime(ts_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRUSSELS_TZ).timestamp()
            except ValueError: continue
    try: return float(plan_p.stat().st_mtime) if plan_p.is_file() else 0.0
    except OSError: return 0.0

def resolve_batch_target_root(bdir: Path, q_row: Mapping[str, Any], repo_root: Path, resolve_target_spec_fn: Optional[Callable[..., Dict[str, Any]]] = None, orch_root: Optional[Path] = None) -> Optional[Path]:
    """[ORCH-BATCH-01] Resolves isolated target root directory without falling back to repo_root for non-geo-etl lots."""
    p_doc = safe_load_yaml_dict(bdir / "batch_plan.yaml")
    if (t_rel := str(p_doc.get("target_root_rel") or "").strip()):
        return repo_root.resolve() if t_rel == "." else (repo_root / t_rel).resolve()
    tgt = infer_batch_target(dict(q_row), batch_dir=bdir)
    if resolve_target_spec_fn is not None:
        try: return Path(str(resolve_target_spec_fn(repo_root, target_ref=tgt, orchestrator_root=orch_root)["root_dir"])).resolve()
        except (ValueError, KeyError, OSError): return repo_root.resolve() if tgt == "geo-etl" else None
    return repo_root.resolve() if tgt == "geo-etl" else None

def read_fresh_target_error_report(t_root: Optional[Path], bdir: Path, *, q_row: Optional[Mapping[str, Any]] = None, p_doc: Any = None, min_mtime: Optional[float] = None) -> str:
    """[ORCH-BATCH-01] Reads t_root/tmp/last_error_report.txt strictly if target-confined and mtime >= batch start."""
    if t_root is None or not (qa_p := t_root / "tmp/last_error_report.txt").is_file(): return ""
    eff_min = float(min_mtime) if min_mtime is not None else resolve_batch_started_epoch(bdir, q_row, p_doc)
    try:
        if eff_min > 0.0 and qa_p.stat().st_mtime < eff_min: return ""
        return qa_p.read_text(encoding="utf-8", errors="replace").strip()
    except OSError: return ""

def snapshot_brain_conv_ids(brain_dir: Optional[Path] = None) -> Set[str]:
    """[ORCH-BATCH-01] Captures existing AGY brain conversation directory names without raising on OSError."""
    base = brain_dir if brain_dir is not None else (Path(eb) if (eb := os.environ.get("AGY_BRAIN_DIR", "").strip()) else Path.home() / ".gemini/antigravity-cli/brain")
    ids: Set[str] = set()
    try:
        if base.is_dir():
            with os.scandir(base) as it:
                for ent in it:
                    try:
                        if ent.is_dir(follow_symlinks=False): ids.add(ent.name)
                    except OSError: continue
    except OSError: return ids
    return ids

def collect_heal_diagnostics(*, phase_norm: str, mode_norm: str, stderr_text: str, error_report_text: str, bdir: Path, step_dir: Path, rep_target: Path, rel_target: str, t_root: Path, repo_root: Path, orch_root: Path, ssot_dir: Optional[Path], eff_target: str, p_doc: Any, max_stderr_chars: int, extract_manifest_fn: Callable[..., Any], read_queue_rows_fn: Optional[Callable[..., List[Dict[str, Any]]]] = None) -> Tuple[str, str]:
    """[ORCH-BATCH-01] Collects missing stderr/report diagnostics for qa, spawn, om_lint, or run phases."""
    from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import MAX_SPAWN_DEPTH
    err_txt, rep_err = stderr_text or "", error_report_text or ""
    if phase_norm == "qa" and not rep_err: rep_err = read_fresh_target_error_report(t_root, bdir, p_doc=p_doc)
    elif phase_norm == "spawn" and not err_txt and not rep_err:
        if rep_target.is_file():
            try:
                if extract_manifest_fn(rep_target.read_text(encoding="utf-8", errors="replace"), root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is None and mode_norm == "READ_ONLY_PLAN":
                    err_txt = "[ORCH-BATCH-01] Fail-Fast: completed without mandatory AUTO_PLAN_MANIFEST_START block."
            except (ValueError, RuntimeError) as exc: err_txt = str(exc)
        if not err_txt:
            p_bid = str((p_doc.get("batch_id") if isinstance(p_doc, dict) else None) or bdir.name)
            q_rows = read_queue_rows_fn(ensure_exists=False) if read_queue_rows_fn is not None else []
            p_dep = max(int((p_doc.get("spawn_depth") if isinstance(p_doc, dict) else 0) or 0), max((int(r.get("spawn_depth") or 0) for r in q_rows if str(r.get("batch_id") or "") == p_bid), default=0))
            if p_dep >= MAX_SPAWN_DEPTH: err_txt = f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{p_bid}', spawn_depth={p_dep})."
            elif (mst_p := bdir / "batch_master.log").is_file(): err_txt = mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()[-max_stderr_chars:]
    elif phase_norm == "om_lint" and not err_txt and not rep_err and rep_target.is_file():
        if (issues := lint_mission_report(t_root, ssot_dir, orch_root, repo_root, rel_target, rep_target)): err_txt = "\n".join(issues)
    elif phase_norm == "run" and not err_txt and not rep_err:
        act_p, mst_p = step_dir / ("inv_thinking.log" if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else "run_thinking.log"), bdir / "batch_master.log"
        act_t = act_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if act_p.is_file() else ""
        mst_tail = (mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if mst_p.is_file() else "")[-max_stderr_chars:]
        add_mst = bool(act_t and mst_tail and any(k in mst_tail.lower() for k in ("timeouterror", "traceback", "fork/exec")) and mst_tail not in act_t)
        err_txt = ((f"{act_t}\n{mst_tail}" if add_mst else act_t) if act_t else mst_tail)[-max_stderr_chars:]
    return err_txt, rep_err

def run_agy_heal_pass(prompt: str, log_path: Path, timeout_sec: float, attempt: int, max_attempts: int, *, run_model: str, run_effort: Optional[str], target_root: Path, target_pythonpath: Path, target_container: str = "", tier2_runner: Optional[Callable[..., int]] = None) -> int:
    """[ORCH-BATCH-01] Runs one bounded agy 1.5.30 heal pass (host, docker, or injected runner) with AWS isolation."""
    from tools.agy_run import build_isolated_agy_env, redact_aws_secrets
    from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
    from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS
    from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
    from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_ACTIVE_ENV
    iso_env = {**build_isolated_agy_env(root_dir=target_pythonpath), SELF_HEAL_ACTIVE_ENV: "1"}
    if tier2_runner is not None: return int(tier2_runner(prompt=prompt, log_path=log_path, timeout_sec=timeout_sec, env=iso_env, attempt=attempt, max_attempts=max_attempts))
    has_sfx = "-" in run_model and run_model.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS
    effort_args = ["--effort", run_effort] if run_effort and not has_sfx else []
    flags = ["--dangerously-skip-permissions", "--model", run_model, *effort_args, "--disable-slash-commands", "--print-timeout", f"{max(1, int(timeout_sec))}s", "--print", prompt]
    if target_container: proc = AgyDockerExecMixin.run_container_command(target_container, ["agy", *flags], workdir="/app", extra_env={SELF_HEAL_ACTIVE_ENV: "1"}, timeout_s=timeout_sec)
    else: proc = subprocess.run([AgySettingsMixin._resolve_agy_binary(), *flags], cwd=str(target_root), env=iso_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
    log_path.write_text(redact_aws_secrets((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")), encoding="utf-8")
    return int(proc.returncode)

def verify_run_deliverable_closed(rep_target: Path, step_dir: Path, heal_log: Path, mode_norm: str, rc: int, *, repo_root: Path, eff_target: str, orch_root: Path, extract_manifest_fn: Callable[..., Any]) -> Tuple[bool, str]:
    """[ORCH-BATCH-01] Verifies final_report.md, optional AUTO_PLAN_MANIFEST, and closure markers."""
    from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _AUTO_CONT_BLOCK_RE
    from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE
    if not rep_target.is_file() or not (rep_txt := rep_target.read_text(encoding="utf-8", errors="replace")).strip(): return False, ""
    err_msg, plan_ok = "", True
    if mode_norm == "READ_ONLY_PLAN":
        try:
            plan_ok = extract_manifest_fn(rep_txt, root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is not None
            if not plan_ok: err_msg = "[ORCH-BATCH-01] Fail-Fast: missing mandatory AUTO_PLAN_MANIFEST block."
        except (ValueError, RuntimeError) as exc: plan_ok, err_msg = False, str(exc)
    log_ps = (heal_log, step_dir / "run_thinking.log", *([step_dir / "inv_thinking.log"] if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else []))
    clean_logs = ["\n".join(ln for ln in (b.split("=================================\n", 1)[1] if "=================================\n" in b else b).rsplit("--- [USAGE FIN] ---", 1)[0].splitlines() if not ln.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")) for p in log_ps if p.is_file() for b in (p.read_text(encoding="utf-8", errors="replace"),)]
    eff_log = _AUTO_CONT_BLOCK_RE.sub("", "\n".join(clean_logs))
    has_close = "=== RAPPORT DE CLÔTURE ===" in eff_log or "[TÉLÉMÉTRIE FIN]" in eff_log or any(_CLOSURE_FRAG_RE.match(ln.strip()) for ln in eff_log.splitlines())
    return bool(plan_ok and (has_close or rc == 0)), err_msg

def write_failure_diagnosis(batch_dir: Path, q_row: Mapping[str, Any], *, exit_code: int, error_reason: str, repo_root: Path, target_root: Optional[Path] = None, raw_error: str = "", started_at: str = "", ended_at: str = "") -> Dict[str, Any]:
    """[ORCH-BATCH-01] Classifies pre_boot_harness vs runtime_qa failure and atomically writes failure_diagnosis.json."""
    from tools.agy_run import redact_aws_secrets
    from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import FATAL_SIGNAL_EXIT_CODES, SELF_HEAL_EVENTS_FILENAME
    from tools.mixins.batch_scheduler.mixin_batch_pty_healing import PTY_STARTUP_STALL_MARKER, PTY_WORKSPACE_TRUST_MARKER
    bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
    p_doc, eff_target, t_root = safe_load_yaml_dict(bdir / "batch_plan.yaml"), infer_batch_target(dict(q_row), batch_dir=bdir), (target_root if target_root is not None else resolve_batch_target_root(bdir, q_row, repo_root))
    eff_start, eff_end, err_r, sources, chunks, ev_list = (started_at or str(q_row.get("started_at") or "")), (ended_at or str(q_row.get("ended_at") or "")), (error_reason or str(q_row.get("error_reason") or "")).strip(), [], [], []
    if (raw_s := (raw_error or "").strip()): sources.append("raw_error"); chunks.append(raw_s)
    if (dq_p := bdir / "dequeue_error.md").is_file() and (dq_t := dq_p.read_text(encoding="utf-8", errors="replace").strip()): sources.append("dequeue_error.md"); chunks.append(f"[dequeue_error.md]\n{dq_t[:_MAX_DIAG_EXCERPT_CHARS]}")
    if (mst_p := bdir / "batch_master.log").is_file() and (mst_t := mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()): sources.append("batch_master.log"); chunks.append(f"[batch_master.log]\n{mst_t[-_MAX_DIAG_EXCERPT_CHARS:]}")
    for sd in (sorted(d for d in bdir.glob("*__*") if d.is_dir())[:1] if bdir.is_dir() else []):
        for lp in (sd / "run_thinking.log", sd / "inv_thinking.log", *sorted(sd.glob("heal_attempt*.log"))[-1:]):
            if lp.is_file() and (lt := lp.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()): sources.append(f"{sd.name}/{lp.name}"); chunks.append(f"[{lp.name}]\n{lt[-_MAX_DIAG_EXCERPT_CHARS:]}")
    if (ev_p := bdir / SELF_HEAL_EVENTS_FILENAME).is_file():
        for raw_ln in ev_p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_ln.strip(): continue
            try:
                if isinstance((ev := json.loads(raw_ln)), dict): ev_list.append(ev)
            except json.JSONDecodeError: continue
        if ev_list: sources.append(SELF_HEAL_EVENTS_FILENAME); chunks.append(f"[{SELF_HEAL_EVENTS_FILENAME}] " + "; ".join(f"T{e.get('tier', 0)}:{e.get('phase', '')}:{e.get('reason', '')}={e.get('verdict', '')}" for e in ev_list[-3:]))
    fresh_qa = read_fresh_target_error_report(t_root, bdir, q_row={**dict(q_row), **({"started_at": eff_start} if eff_start else {})}, p_doc=p_doc)
    if fresh_qa: sources.append("tmp/last_error_report.txt"); chunks.append(f"[tmp/last_error_report.txt]\n{fresh_qa[:_MAX_DIAG_EXCERPT_CHARS]}")
    low_all, code = "\n".join([err_r, *chunks]).lower(), int(exit_code)
    f_cls, f_sub = (
        ("pre_boot_harness", "git_dirty") if (err_r == "git_dirty" or "git working tree is not clean" in low_all)
        else ("pre_boot_harness", "missing_run_script") if err_r == "missing_run_script"
        else ("pre_boot_harness", "dequeue_lint") if (err_r in _DEQUEUE_SUBTYPE_CODES or any(c in low_all for c in _DEQUEUE_SUBTYPE_CODES))
        else ("pre_boot_harness", "pty_preboot_guard") if any(k in low_all for k in (PTY_WORKSPACE_TRUST_MARKER.lower(), "workspace trust", "do you trust"))
        else ("pre_boot_harness", "pty_startup_stall") if (PTY_STARTUP_STALL_MARKER.lower() in low_all or "pty_startup_stall" in low_all)
        else ("pre_boot_harness", "docker_not_running") if any(k in low_all for k in ("docker container", "is not running", "docker daemon"))
        else ("runtime_qa", "read_only_confinement_breach") if (err_r == "read_only_git_dirty" or any(k in low_all for k in _RO_BREACH_TOKS))
        else ("runtime_qa", "signal_abort") if (code in FATAL_SIGNAL_EXIT_CODES or err_r == "stopped_by_user")
        else ("runtime_qa", "quota_exhausted") if any(k in low_all for k in _QUOTA_TOKS)
        else ("runtime_qa", "phase_timeout") if any(k in low_all for k in _TIMEOUT_TOKS)
        else ("runtime_qa", "spawn_manifest_error") if any(k in low_all for k in ("auto_plan_manifest", "batch_spawn_plan", "max_spawn_depth", "spawn_plan_from_report", "spawn_manifest"))
        else ("runtime_qa", "qa_failure") if (fresh_qa or any(k in low_all for k in ("make check-q", "tmp/last_error_report.txt", "pytest", "mypy", "budget audit", "qa failed", "qa_failure")))
        else ("runtime_qa", "deliverable_incomplete") if any(k in low_all for k in ("final_report.md", "rapport de clôture", "télémétrie fin", "missing closure", "deliverable_incomplete"))
        else ("runtime_qa", "runtime_error")
    )
    payload: Dict[str, Any] = {
        "schema_version": 1, "batch_id": str(q_row.get("batch_id") or bdir.name), "build_id": str(q_row.get("build_id") or p_doc.get("build_id") or ""),
        "lot": int(q_row.get("lot") or p_doc.get("lot") or 0), "lot_minor": int(q_row.get("lot_minor") or p_doc.get("lot_minor") or 0),
        "target": eff_target, "exit_code": code, "error_reason": err_r, "failure_class": f_cls, "failure_subtype": f_sub,
        "started_at": eff_start, "ended_at": eff_end, "diagnosed_at": now_brussels().strftime("%Y-%m-%d %H:%M:%S"),
        "self_heal_events_count": len(ev_list), "sources_checked": sources, "excerpt": redact_aws_secrets("\n".join(chunks).strip())[:_MAX_DIAG_EXCERPT_CHARS],
    }
    atomic_write_json(bdir / FAILURE_DIAGNOSIS_FILENAME, payload, rule_tag="[ORCH-BATCH-01]")
    return payload
