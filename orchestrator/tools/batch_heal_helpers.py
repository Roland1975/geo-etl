# tools/batch_heal_helpers.py
"""[ORCH-BATCH-01] Pure helper functions for bounded Tier-1/Tier-2 self-healing passes and diagnostics."""

import json, subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def check_git_porcelain_dirty(repo_root: Path) -> List[str]:
    """[ORCH-BATCH-01] Returns up to 10 non-empty git status --porcelain entries, or [] when clean."""
    proc = subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()][:10] if (proc.returncode == 0 and proc.stdout.strip()) else []


def has_prior_tier1_spawn_event(batch_dir: Path, seq: str) -> bool:
    """[ORCH-BATCH-01] Checks whether the latest spawn self-heal event for seq was already Tier-1."""
    from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_EVENTS_FILENAME

    ev_path = batch_dir / SELF_HEAL_EVENTS_FILENAME
    if not ev_path.is_file():
        return False
    for raw_ln in reversed(ev_path.read_text(encoding="utf-8", errors="replace").splitlines()):
        if not raw_ln.strip():
            continue
        try: ev_d = json.loads(raw_ln)
        except json.JSONDecodeError: continue
        if isinstance(ev_d, dict) and str(ev_d.get("seq") or "") == str(seq) and str(ev_d.get("phase") or "").strip().lower() == "spawn":
            return int(ev_d.get("tier") or 0) == 1
    return False


def format_timeout_log(exc: BaseException, label: str, timeout_sec: float) -> str:
    """[ORCH-BATCH-01] Formats and redacts a timeout exception log payload for a self-heal pass."""
    from tools.agy_run import redact_aws_secrets

    parts: List[str] = []
    for attr in ("stdout", "stderr"):
        raw: Any = getattr(exc, attr, None)
        if raw:
            parts.append(raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw))
    parts.append(f"{exc}\n[ORCH-BATCH-01] {label} timed out after {timeout_sec:.1f}s.\n")
    return redact_aws_secrets("\n".join(parts))


def lint_mission_report(target_root: Path, ssot_dir: Optional[Path], orch_root: Path, repo_root: Path, rel_path: str, rep_target: Path) -> List[str]:
    """[ORCH-BATCH-01] Lints a mission file using a lazy local OmManagerTool import (zero cycle)."""
    from tools.om_manager import OmManagerTool

    tool = OmManagerTool(root_dir=target_root, ssot_dir=ssot_dir, orchestrator_root=orch_root, repo_root=repo_root)
    return tool.lint_mission_text(rel_path, rep_target.read_text(encoding="utf-8", errors="replace"), preflight=False)


def run_target_qa_cmd(cmd: str, target_root: Path, target_pythonpath: Path, target_container: str = "") -> subprocess.CompletedProcess[str]:
    """[ORCH-BATCH-01] Executes a declarative target QA command in host shell or target container with AWS isolation."""
    from tools.agy_run import build_isolated_agy_env
    from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin

    if target_container:
        return AgyDockerExecMixin.run_container_command(target_container, cmd, workdir="/app")
    return subprocess.run(["sh", "-c", cmd], cwd=str(target_root), env=build_isolated_agy_env(root_dir=target_pythonpath), capture_output=True, text=True, check=False)


def collect_heal_diagnostics(
    *, phase_norm: str, mode_norm: str, stderr_text: str, error_report_text: str, bdir: Path, step_dir: Path,
    rep_target: Path, rel_target: str, t_root: Path, repo_root: Path, orch_root: Path, ssot_dir: Optional[Path],
    eff_target: str, p_doc: Any, max_stderr_chars: int, extract_manifest_fn: Callable[..., Any],
    read_queue_rows_fn: Optional[Callable[..., List[Dict[str, Any]]]] = None,
) -> Tuple[str, str]:
    """[ORCH-BATCH-01] Collects missing stderr/report diagnostics for qa, spawn, om_lint, or run phases."""
    from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import MAX_SPAWN_DEPTH

    err_txt, rep_err = stderr_text or "", error_report_text or ""
    qa_rep = (t_root / "tmp/last_error_report.txt") if (t_root / "tmp/last_error_report.txt").is_file() else (repo_root / "tmp/last_error_report.txt")
    if phase_norm == "qa" and not rep_err and qa_rep.is_file():
        rep_err = qa_rep.read_text(encoding="utf-8", errors="replace")
    elif phase_norm == "spawn" and not err_txt and not rep_err:
        if rep_target.is_file():
            try:
                manifest = extract_manifest_fn(rep_target.read_text(encoding="utf-8", errors="replace"), root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root)
                if manifest is None and mode_norm == "READ_ONLY_PLAN":
                    err_txt = "[ORCH-BATCH-01] Fail-Fast: completed without mandatory AUTO_PLAN_MANIFEST_START block."
            except (ValueError, RuntimeError) as exc:
                err_txt = str(exc)
        if not err_txt:
            p_bid = str((p_doc.get("batch_id") if isinstance(p_doc, dict) else None) or bdir.name)
            q_rows = read_queue_rows_fn(ensure_exists=False) if read_queue_rows_fn is not None else []
            p_dep = max(int((p_doc.get("spawn_depth") if isinstance(p_doc, dict) else 0) or 0), max((int(r.get("spawn_depth") or 0) for r in q_rows if str(r.get("batch_id") or "") == p_bid), default=0))
            if p_dep >= MAX_SPAWN_DEPTH:
                err_txt = f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{p_bid}', spawn_depth={p_dep})."
            elif (mst_p := bdir / "batch_master.log").is_file():
                err_txt = mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()[-max_stderr_chars:]
    elif phase_norm == "om_lint" and not err_txt and not rep_err and rep_target.is_file():
        if (issues := lint_mission_report(t_root, ssot_dir, orch_root, repo_root, rel_target, rep_target)):
            err_txt = "\n".join(issues)
    elif phase_norm == "run" and not err_txt and not rep_err:
        act_p = step_dir / ("inv_thinking.log" if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else "run_thinking.log")
        mst_p = bdir / "batch_master.log"
        act_t = act_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if act_p.is_file() else ""
        mst_tail = (mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if mst_p.is_file() else "")[-max_stderr_chars:]
        add_mst = bool(act_t and mst_tail and any(k in mst_tail.lower() for k in ("timeouterror", "traceback", "fork/exec")) and mst_tail not in act_t)
        err_txt = ((f"{act_t}\n{mst_tail}" if add_mst else act_t) if act_t else mst_tail)[-max_stderr_chars:]
    return err_txt, rep_err


def run_agy_heal_pass(
    prompt: str, log_path: Path, timeout_sec: float, attempt: int, max_attempts: int, *,
    run_model: str, run_effort: Optional[str], target_root: Path, target_pythonpath: Path,
    target_container: str = "", tier2_runner: Optional[Callable[..., int]] = None,
) -> int:
    """[ORCH-BATCH-01] Runs one bounded agy 1.5.30 heal pass (host, docker, or injected runner) with AWS isolation."""
    from tools.agy_run import build_isolated_agy_env, redact_aws_secrets
    from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
    from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS
    from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
    from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_ACTIVE_ENV

    iso_env = {**build_isolated_agy_env(root_dir=target_pythonpath), SELF_HEAL_ACTIVE_ENV: "1"}
    if tier2_runner is not None:
        return int(tier2_runner(prompt=prompt, log_path=log_path, timeout_sec=timeout_sec, env=iso_env, attempt=attempt, max_attempts=max_attempts))
    has_sfx = "-" in run_model and run_model.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS
    effort_args = ["--effort", run_effort] if run_effort and not has_sfx else []
    flags = ["--dangerously-skip-permissions", "--model", run_model, *effort_args, "--disable-slash-commands", "--print-timeout", f"{max(1, int(timeout_sec))}s", "--print", prompt]
    if target_container:
        proc = AgyDockerExecMixin.run_container_command(target_container, ["agy", *flags], workdir="/app", extra_env={SELF_HEAL_ACTIVE_ENV: "1"}, timeout_s=timeout_sec)
    else:
        proc = subprocess.run([AgySettingsMixin._resolve_agy_binary(), *flags], cwd=str(target_root), env=iso_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
    log_path.write_text(redact_aws_secrets((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")), encoding="utf-8")
    return int(proc.returncode)


def verify_run_deliverable_closed(
    rep_target: Path, step_dir: Path, heal_log: Path, mode_norm: str, rc: int, *,
    repo_root: Path, eff_target: str, orch_root: Path, extract_manifest_fn: Callable[..., Any],
) -> Tuple[bool, str]:
    """[ORCH-BATCH-01] Verifies final_report.md, optional AUTO_PLAN_MANIFEST, and closure markers."""
    from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _AUTO_CONT_BLOCK_RE
    from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE

    if not rep_target.is_file() or not (rep_txt := rep_target.read_text(encoding="utf-8", errors="replace")).strip():
        return False, ""
    err_msg = ""
    if mode_norm != "READ_ONLY_PLAN":
        plan_ok = True
    else:
        try:
            plan_ok = extract_manifest_fn(rep_txt, root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is not None
            if not plan_ok:
                err_msg = "[ORCH-BATCH-01] Fail-Fast: missing mandatory AUTO_PLAN_MANIFEST block."
        except (ValueError, RuntimeError) as exc:
            plan_ok, err_msg = False, str(exc)
    log_ps = (heal_log, step_dir / "run_thinking.log", *([step_dir / "inv_thinking.log"] if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else []))
    clean_logs = [
        "\n".join(ln for ln in (b.split("=================================\n", 1)[1] if "=================================\n" in b else b).rsplit("--- [USAGE FIN] ---", 1)[0].splitlines() if not ln.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END="))
        for p in log_ps if p.is_file() for b in (p.read_text(encoding="utf-8", errors="replace"),)
    ]
    eff_log = _AUTO_CONT_BLOCK_RE.sub("", "\n".join(clean_logs))
    has_close = "=== RAPPORT DE CLÔTURE ===" in eff_log or "[TÉLÉMÉTRIE FIN]" in eff_log or any(_CLOSURE_FRAG_RE.match(ln.strip()) for ln in eff_log.splitlines())
    return bool(plan_ok and (has_close or rc == 0)), err_msg
