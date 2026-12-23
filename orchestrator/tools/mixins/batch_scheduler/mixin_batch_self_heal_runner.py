# tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py
"""[ORCH-BATCH-01] Bounded Tier-1/Tier-2 self-healing runner with agy 1.5.30 flag order, EPERM 1x retry, and CLI hooks."""

import fcntl, json, os, subprocess, time, yaml
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from tools.base_tool import now_brussels, parse_lot_from_name
from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS, _AUTO_CONT_BLOCK_RE
from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, MAX_SPAWN_DEPTH
from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_ACTIVE_ENV, SELF_HEAL_EVENTS_FILENAME
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME
from tools.om_manager import OmManagerTool

_MAX_STDERR_CHARS, _MAX_REPORT_CHARS = 2000, 4000
_VALID_HEAL_PHASES, _VALID_HEAL_MODES = ("run", "qa", "spawn", "om_lint"), ("WRITE_COMMIT", "READ_ONLY_PLAN", "READ_ONLY")


class BatchSelfHealRunnerMixin:
    """[ORCH-BATCH-01] Orthogonal Tier-2 bounded LLM self-healing runner and observability mixin."""

    @staticmethod
    def build_self_heal_prompt(phase: str, mode: str, seq: str, slug: str, batch_dir: Path, exit_code: int, attempt: int = 1, max_attempts: int = 2, stderr_text: str = "", error_report_text: str = "", root_dir: Path = Path("."), target_spec: Optional[Dict[str, Any]] = None) -> str:
        """[ORCH-BATCH-01] Builds bounded diagnostic prompt respecting Single-Writer and scope confinement."""
        phase_norm, mode_norm = (phase or "").strip().lower(), (mode or "").strip().upper()
        t_root = Path(target_spec["root_dir"]) if target_spec is not None else root_dir
        t_is_def = True if target_spec is None else bool(target_spec["is_default"])
        bdir = batch_dir if batch_dir.is_absolute() else (root_dir / batch_dir)
        matched = sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir()) if bdir.is_dir() else []
        step_dir = matched[0] if matched else (bdir / f"{seq}__{slug}")
        s_res, r_res = step_dir.resolve(), root_dir.resolve()
        step_rel = s_res.as_posix() if (not t_is_def and target_spec is not None and not str(target_spec["docker_container"] or "").strip()) else (s_res.relative_to(r_res).as_posix() if s_res.is_relative_to(r_res) else step_dir.as_posix())
        raw_err, raw_rep = (stderr_text or "").strip(), (error_report_text or "").strip()
        if not raw_rep and phase_norm == "qa":
            qa_rep = next((p for p in (t_root / "tmp/last_error_report.txt", root_dir / "tmp/last_error_report.txt") if p.is_file()), None)
            if qa_rep is not None: raw_rep = qa_rep.read_text(encoding="utf-8", errors="replace").strip()
        err_excerpt = (raw_err[: _MAX_STDERR_CHARS - 16] + "\n...[truncated]") if len(raw_err) > _MAX_STDERR_CHARS else raw_err
        rep_excerpt = (raw_rep[: _MAX_REPORT_CHARS - 16] + "\n...[truncated]") if len(raw_rep) > _MAX_REPORT_CHARS else raw_rep
        qa_parts = [str(target_spec[k]).strip() for k in ("sync_headers_command", "tree_command", "qa_command", "smoke_command") if target_spec is not None and str(target_spec.get(k) or "").strip()]
        qa_chain = " && ".join(qa_parts) if qa_parts else "make check-q"
        qa_goal = f"Fix QA failures reported below in target '{(target_spec or {}).get('name', DEFAULT_TARGET_NAME)}' so '{qa_chain}' passes."
        goal_map = {"qa": qa_goal, "spawn": f"Fix AUTO_PLAN_MANIFEST in '{step_rel}/final_report.md' (between {AUTO_PLAN_START_MARKER} and {AUTO_PLAN_END_MARKER}) so extract_auto_plan_manifest and tools/batch_spawn_plan.py succeed.", "om_lint": "Fix canonical OM sections and unresolved placeholders so OmManagerTool.lint_mission_text reports 0 issues.", "run": f"Complete '{step_rel}/final_report.md' (with valid AUTO_PLAN_MANIFEST if READ_ONLY_PLAN) and emit the closure block ('=== RAPPORT DE CLÔTURE ===' / '[TÉLÉMÉTRIE FIN]')."}
        lines = [f"[ORCH-BATCH-01] Bounded Tier-2 Self-Healing Pass (attempt {int(attempt)}/{int(max_attempts)})", f"Context: phase={phase_norm} | mode={mode_norm} | seq={seq} | slug={slug} | exit_code={int(exit_code)} | step_dir={step_rel}", f"Objective: {goal_map.get(phase_norm, goal_map['run'])}", "SINGLE-WRITER CONTRACT: Strictly forbidden to create, write, append, or redirect into 'run_thinking.log' or 'inv_thinking.log'."]
        if not t_is_def and target_spec is not None: lines.append(f"TARGET SCOPE CONFINEMENT ({target_spec['name']}): Only mutate files under {target_spec['allowed_git_prefixes']} (root='{target_spec['root_rel']}'); zero edits outside target scope.")
        if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN"): lines.append(f"STRICT CONFINEMENT ({mode_norm}): ZERO mutations allowed on any Git-tracked file ('git status --porcelain' MUST remain empty). Only editing '{step_rel}/final_report.md' is permitted.")
        if err_excerpt: lines.extend(["", "=== STDERR / FAILURE DIAGNOSTIC ===", err_excerpt])
        if rep_excerpt: lines.extend(["", f"=== {'tmp/last_error_report.txt' if phase_norm == 'qa' else 'ERROR DIAGNOSTIC'} ===", rep_excerpt])
        return "\n".join(lines) + "\n"

    @staticmethod
    def _append_self_heal_event(batch_dir: Path, event: Mapping[str, Any]) -> Path:
        """[ORCH-BATCH-01] Atomically appends a JSONL self-heal event under exclusive flock."""
        batch_dir.mkdir(parents=True, exist_ok=True); events_path = batch_dir / SELF_HEAL_EVENTS_FILENAME
        norm: Dict[str, Any] = {"ts_brussels": str(event.get("ts_brussels") or now_brussels().strftime("%Y-%m-%d %H:%M:%S")), "seq": str(event.get("seq") or ""), "phase": str(event.get("phase") or "").strip().lower(), "mode": str(event.get("mode") or "").strip().upper(), "tier": int(event.get("tier") or 0), "category": str(event.get("category") or "fatal"), "reason": str(event.get("reason") or ""), "action": str(event.get("action") or "noop"), "attempt": int(event.get("attempt") or 0), "max_attempts": int(event.get("max_attempts") or 0), "duration_s": round(max(0.0, float(event.get("duration_s") or 0.0)), 4), "verdict": str(event.get("verdict") or "FATAL"), "changes": list(event.get("changes") or [])}
        with open(events_path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try: fh.write(json.dumps(norm, ensure_ascii=False) + "\n"); fh.flush(); os.fsync(fh.fileno())
            finally: fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return events_path

    @staticmethod
    def summarize_batch_self_heal(batch_dir: Path) -> Optional[str]:
        """[ORCH-BATCH-01] Renders concise T1/T2/AR self-heal telemetry summary line for batch-status."""
        if not (events_path := batch_dir / SELF_HEAL_EVENTS_FILENAME).is_file(): return None
        events: List[Dict[str, Any]] = []
        for raw_ln in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_ln.strip(): continue
            try:
                if isinstance((parsed := json.loads(raw_ln)), dict): events.append(parsed)
            except json.JSONDecodeError: continue
        if not events: return None
        t1_evs, t2_evs, t3_evs = ([e for e in events if int(e.get("tier") or 0) == t] for t in (1, 2, 3))
        t1_ok, t2_ok, t3_ok = [sum(1 for e in evs if str(e.get("verdict") or "").upper() == "RECOVERED") for evs in (t1_evs, t2_evs, t3_evs)]
        verdict, ar_seg = str(events[-1].get("verdict") or "UNKNOWN").upper(), (f" AR={t3_ok}/{len(t3_evs)}" if t3_evs else "")
        parsed_lot = parse_lot_from_name(batch_dir.name)
        lot_lbl = f"lot{parsed_lot[0]}.{parsed_lot[1]}" if parsed_lot is not None else batch_dir.name
        return f"🔧 [SELF-HEAL] {lot_lbl}: T1={t1_ok}/{len(t1_evs)} T2={t2_ok}/{len(t2_evs)}{ar_seg} ({verdict})"

    def run_self_heal_recovery(self: Any, batch_dir: Path, seq: str, slug: str, phase: str, mode: str, exit_code: int, stderr_text: str = "", error_report_text: str = "", target_path: Optional[Path] = None, max_attempts: Optional[int] = None, heal_timeout: Optional[float] = None, run_model: Optional[str] = None, effort: Optional[str] = None, tier2_runner: Optional[Callable[..., int]] = None, target: Optional[str] = None) -> int:
        """[ORCH-BATCH-01] Executes bounded Tier-1 (incl. EPERM 1x) -> Tier-2 LLM healing with declarative CLI hooks."""
        from tools.agy_run import build_isolated_agy_env, redact_aws_secrets
        start_wall, phase_norm, mode_norm = time.monotonic(), (phase or "").strip().lower(), (mode or "").strip().upper()
        if phase_norm not in _VALID_HEAL_PHASES: raise ValueError(f"[ORCH-BATCH-01] Unsupported self-heal phase '{phase}'; expected {_VALID_HEAL_PHASES}.")
        if mode_norm not in _VALID_HEAL_MODES: raise ValueError(f"[ORCH-BATCH-01] Unsupported self-heal mode '{mode}'; expected {_VALID_HEAL_MODES}.")
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        p_doc = (yaml.safe_load((bdir / "batch_plan.yaml").read_text(encoding="utf-8", errors="replace")) or {}) if (bdir / "batch_plan.yaml").is_file() else {}
        eff_target = (target or "").strip() or str((p_doc.get("target") if isinstance(p_doc, dict) else "") or "").strip() or DEFAULT_TARGET_NAME
        t_spec = self.resolve_target_spec(repo_root, target_ref=eff_target, orchestrator_root=orch_root)
        t_root, t_is_def, t_container = Path(t_spec["root_dir"]), bool(t_spec["is_default"]), str(t_spec["docker_container"] or "").strip()
        t_pypath = (repo_root / t_spec["pythonpath_rel"]).resolve()
        qa_only_cmd = " && ".join(str(t_spec[k]).strip() for k in ("qa_command", "smoke_command") if str(t_spec.get(k) or "").strip())
        qa_full_cmd = " && ".join(str(t_spec[k]).strip() for k in ("sync_headers_command", "tree_command", "qa_command", "smoke_command") if str(t_spec.get(k) or "").strip())
        run_t_cmd: Any = lambda cmd: (AgyDockerExecMixin.run_container_command(t_container, cmd, workdir="/app") if t_container else subprocess.run(["sh", "-c", cmd], cwd=str(t_root), env=build_isolated_agy_env(root_dir=t_pypath), capture_output=True, text=True, check=False))
        matched = sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir()) if bdir.is_dir() else []
        step_dir = matched[0] if matched else (bdir / f"{seq}__{slug}")
        rep_target = (target_path if target_path.is_absolute() else (repo_root / target_path)) if target_path is not None else (step_dir / "final_report.md")
        rep_res, t_root_res, root_res = rep_target.resolve(), t_root.resolve(), repo_root.resolve()
        rel_t = rep_res.relative_to(t_root_res).as_posix() if rep_res.is_relative_to(t_root_res) else (rep_res.relative_to(root_res).as_posix() if rep_res.is_relative_to(root_res) else rep_target.as_posix())
        tool_settings = getattr(self, "config", None)
        eff_max, eff_to = self.resolve_self_heal_max_attempts(override=max_attempts, config=tool_settings), AgySettingsMixin.resolve_batch_timeout("self_heal", override=heal_timeout, config=tool_settings)
        if os.environ.get(SELF_HEAL_ACTIVE_ENV, "").strip() == "1":
            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 0, "category": "fatal", "reason": "self_heal_recursion_guard", "action": "abort_recursion", "attempt": 0, "max_attempts": eff_max, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": []})
            print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=self_heal_recursion_guard"); return 1
        git_dirty = bool(mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (g_pre := subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)).returncode == 0 and g_pre.stdout.strip())
        err_txt, rep_err = stderr_text or "", error_report_text or ""
        qa_rep_p = (t_root / "tmp/last_error_report.txt") if (t_root / "tmp/last_error_report.txt").is_file() else (repo_root / "tmp/last_error_report.txt")
        if phase_norm == "qa" and not rep_err and qa_rep_p.is_file(): rep_err = qa_rep_p.read_text(encoding="utf-8", errors="replace")
        elif phase_norm == "spawn" and not err_txt and not rep_err:
            if rep_target.is_file():
                try:
                    if self.extract_auto_plan_manifest(rep_target.read_text(encoding="utf-8", errors="replace"), root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is None and mode_norm == "READ_ONLY_PLAN": err_txt = "[ORCH-BATCH-01] Fail-Fast: completed without mandatory AUTO_PLAN_MANIFEST_START block."
                except (ValueError, RuntimeError) as exc: err_txt = str(exc)
            if not err_txt:
                p_bid, q_rows = str((p_doc.get("batch_id") if isinstance(p_doc, dict) else None) or bdir.name), (self.read_queue_rows(ensure_exists=False) if hasattr(self, "read_queue_rows") else [])
                p_dep = max(int((p_doc.get("spawn_depth") if isinstance(p_doc, dict) else 0) or 0), max((int(r.get("spawn_depth") or 0) for r in q_rows if str(r.get("batch_id") or "") == p_bid), default=0))
                if p_dep >= MAX_SPAWN_DEPTH: err_txt = f"[ORCH-BATCH-01] Fail-Fast: Auto-spawn refused — max_spawn_depth={MAX_SPAWN_DEPTH} exceeded (parent_batch_id='{p_bid}', spawn_depth={p_dep})."
                elif (mst_p := bdir / "batch_master.log").is_file(): err_txt = mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip()[-_MAX_STDERR_CHARS:]
        elif phase_norm == "om_lint" and not err_txt and not rep_err and rep_target.is_file():
            if (lint_issues := OmManagerTool(root_dir=t_root, ssot_dir=getattr(self, "ssot_dir", None), orchestrator_root=orch_root, repo_root=repo_root).lint_mission_text(rel_t, rep_target.read_text(encoding="utf-8", errors="replace"), preflight=False)): err_txt = "\n".join(lint_issues)
        elif phase_norm == "run" and not err_txt and not rep_err:
            act_p, mst_p = step_dir / ("inv_thinking.log" if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else "run_thinking.log"), bdir / "batch_master.log"
            act_t = act_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if act_p.is_file() else ""
            mst_tail = (mst_p.read_text(encoding="utf-8", errors="replace").rsplit("=================================\n", 1)[-1].strip() if mst_p.is_file() else "")[-_MAX_STDERR_CHARS:]
            add_mst = bool(act_t and mst_tail and any(k in mst_tail.lower() for k in ("timeouterror", "traceback", "fork/exec")) and mst_tail not in act_t)
            err_txt = ((f"{act_t}\n{mst_tail}" if add_mst else act_t) if act_t else mst_tail)[-_MAX_STDERR_CHARS:]
        _, _, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(run_model=run_model, effort=effort)
        has_sfx = "-" in c_run_m and c_run_m.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS
        run_agy_pass: Any = lambda p_txt, h_log, r_to, att_i: (
            int(tier2_runner(prompt=p_txt, log_path=h_log, timeout_sec=r_to, env={**build_isolated_agy_env(root_dir=t_pypath), SELF_HEAL_ACTIVE_ENV: "1"}, attempt=att_i, max_attempts=eff_max))
            if tier2_runner is not None
            else (
                (lambda cmd_d: (lambda p_res: (h_log.write_text(redact_aws_secrets((p_res.stdout or "") + ("\n" + p_res.stderr if p_res.stderr else "")), encoding="utf-8"), int(p_res.returncode))[1])(AgyDockerExecMixin.run_container_command(t_container, cmd_d, workdir="/app", extra_env={SELF_HEAL_ACTIVE_ENV: "1"}, timeout_s=r_to)))(["agy", "--dangerously-skip-permissions", "--model", c_run_m, *(["--effort", c_run_e] if c_run_e and not has_sfx else []), "--disable-slash-commands", "--print-timeout", f"{max(1, int(r_to))}s", "--print", p_txt])
                if t_container
                else (lambda cmd_h: (lambda p_res: (h_log.write_text(redact_aws_secrets((p_res.stdout or "") + ("\n" + p_res.stderr if p_res.stderr else "")), encoding="utf-8"), int(p_res.returncode))[1])(subprocess.run(cmd_h, cwd=str(t_root), env={**build_isolated_agy_env(root_dir=t_pypath), SELF_HEAL_ACTIVE_ENV: "1"}, capture_output=True, text=True, timeout=r_to, check=False)))([AgySettingsMixin._resolve_agy_binary(), "--dangerously-skip-permissions", "--model", c_run_m, *(["--effort", c_run_e] if c_run_e and not has_sfx else []), "--disable-slash-commands", "--print-timeout", f"{max(1, int(r_to))}s", "--print", p_txt])
            )
        )
        cls_info = self.classify_premature_exit(phase=phase_norm, mode=mode_norm, exit_code=exit_code, stderr_text=err_txt, error_report_text=rep_err, git_dirty=git_dirty, attempt=0, max_attempts=eff_max)
        if cls_info["category"] == "recoverable_deterministic":
            skip_t1 = False
            if phase_norm == "spawn" and (ev_p := bdir / SELF_HEAL_EVENTS_FILENAME).is_file():
                for raw_ln in reversed(ev_p.read_text(encoding="utf-8", errors="replace").splitlines()):
                    if not raw_ln.strip(): continue
                    try: ev_d = json.loads(raw_ln)
                    except json.JSONDecodeError: continue
                    if isinstance(ev_d, dict) and str(ev_d.get("seq") or "") == str(seq) and str(ev_d.get("phase") or "").strip().lower() == "spawn": skip_t1 = int(ev_d.get("tier") or 0) == 1; break
            if not skip_t1:
                t1_res = self.apply_tier1_deterministic_heal(phase=phase_norm, mode=mode_norm, batch_dir=bdir, seq=seq, target_path=rep_target if phase_norm in ("spawn", "om_lint") else None, stderr_text=err_txt, error_report_text=rep_err, target_spec=t_spec)
                if t1_res["healed"]:
                    if phase_norm == "run" and t1_res.get("action") == "transient_eperm_retry_1x":
                        rem_t1 = max(1.0, eff_to - (time.monotonic() - start_wall))
                        step_dir.mkdir(parents=True, exist_ok=True); eperm_log = step_dir / "heal_attempt1.log"
                        p_txt = self.build_self_heal_prompt(phase=phase_norm, mode=mode_norm, seq=seq, slug=slug, batch_dir=bdir, exit_code=exit_code, attempt=1, max_attempts=1, stderr_text=err_txt, error_report_text=rep_err, root_dir=repo_root, target_spec=t_spec)
                        try: t1_rc = run_agy_pass(p_txt, eperm_log, rem_t1, 1)
                        except (TimeoutError, subprocess.TimeoutExpired) as exc: t1_rc = 124; eperm_log.write_text(redact_aws_secrets(f"{exc}\n[ORCH-BATCH-01] Tier-1 EPERM retry timed out after {rem_t1:.1f}s.\n"), encoding="utf-8")
                        if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (g_e := subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)).returncode == 0 and g_e.stdout.strip():
                            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 1, "category": "fatal", "reason": "read_only_plan_confinement_breach", "action": "abort_confinement_breach", "attempt": 1, "max_attempts": 1, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": [ln.strip() for ln in g_e.stdout.splitlines() if ln.strip()][:10]}); return 1
                        if rep_target.is_file() and (r_txt := rep_target.read_text(encoding="utf-8", errors="replace")).strip():
                            plan_ok = True if mode_norm != "READ_ONLY_PLAN" else (self.extract_auto_plan_manifest(r_txt, root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is not None)
                            clean_l = ["\n".join(ln for ln in (b.split("=================================\n", 1)[1] if "=================================\n" in b else b).rsplit("--- [USAGE FIN] ---", 1)[0].splitlines() if not ln.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")) for p in (eperm_log, step_dir / "run_thinking.log", *([step_dir / "inv_thinking.log"] if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else [])) if p.is_file() for b in (p.read_text(encoding="utf-8", errors="replace"),)]
                            eff_l = _AUTO_CONT_BLOCK_RE.sub("", "\n".join(clean_l))
                            has_cl = "=== RAPPORT DE CLÔTURE ===" in eff_l or "[TÉLÉMÉTRIE FIN]" in eff_l or any(_CLOSURE_FRAG_RE.match(ln.strip()) for ln in eff_l.splitlines())
                            if plan_ok and (has_cl or t1_rc == 0): return 0
                    elif phase_norm == "qa":
                        qa_p = run_t_cmd(qa_only_cmd)
                        if qa_p.returncode == 0: return 0
                        qa_rep_p = (t_root / "tmp/last_error_report.txt") if (t_root / "tmp/last_error_report.txt").is_file() else (repo_root / "tmp/last_error_report.txt")
                        err_txt, rep_err = (qa_p.stderr or qa_p.stdout), (qa_rep_p.read_text(encoding="utf-8", errors="replace") if qa_rep_p.is_file() else rep_err)
                    elif phase_norm == "spawn":
                        try: self.spawn_plan_from_report(batch_dir=bdir, seq=seq, report_path=rep_target, auto_start=False); return 0
                        except (ValueError, RuntimeError) as exc: err_txt = str(exc)
                    elif phase_norm == "om_lint" and rep_target.is_file():
                        if not (lint_post := OmManagerTool(root_dir=t_root, ssot_dir=getattr(self, "ssot_dir", None), orchestrator_root=orch_root, repo_root=repo_root).lint_mission_text(rel_t, rep_target.read_text(encoding="utf-8", errors="replace"), preflight=False)): return 0
                        err_txt = "\n".join(lint_post)
                cls_info = self.classify_premature_exit(phase=phase_norm, mode=mode_norm, exit_code=exit_code, stderr_text=err_txt, error_report_text=rep_err, git_dirty=git_dirty, attempt=0, max_attempts=eff_max)
            if cls_info["category"] == "recoverable_deterministic": cls_info["category"], cls_info["reason"] = ("recoverable_llm", "tier1_residual_escalated_to_llm") if eff_max > 0 else ("fatal", "self_heal_quota_exhausted")
        if cls_info["category"] == "fatal" or eff_max <= 0:
            reason = str(cls_info["reason"]) if cls_info["category"] == "fatal" else "self_heal_quota_exhausted"
            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 0, "category": "fatal", "reason": reason, "action": "fail_fast", "attempt": 0, "max_attempts": eff_max, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": []})
            print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason={reason}"); return 1
        for attempt in range(1, eff_max + 1):
            if (rem_to := eff_to - (time.monotonic() - start_wall)) <= 0.0:
                self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": "fatal", "reason": "self_heal_timeout_exhausted", "action": "timeout_exhausted", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - start_wall, "verdict": "EXHAUSTED", "changes": []})
                print(f"🩹 [AUTO-HEAL TIER-2] phase={phase_norm} seq={seq} attempt={attempt}/{eff_max} verdict=EXHAUSTED"); return 1
            t_att, prompt_txt = time.monotonic(), self.build_self_heal_prompt(phase=phase_norm, mode=mode_norm, seq=seq, slug=slug, batch_dir=bdir, exit_code=exit_code, attempt=attempt, max_attempts=eff_max, stderr_text=err_txt, error_report_text=rep_err, root_dir=repo_root, target_spec=t_spec)
            step_dir.mkdir(parents=True, exist_ok=True); heal_log = step_dir / f"heal_attempt{attempt}.log"
            try: t2_rc = run_agy_pass(prompt_txt, heal_log, rem_to, attempt)
            except (TimeoutError, subprocess.TimeoutExpired) as exc:
                t2_rc = 124
                raw_o: Any = getattr(exc, "stdout", None)
                raw_e: Any = getattr(exc, "stderr", None)
                o_p = raw_o.decode("utf-8", errors="replace") if isinstance(raw_o, bytes) else str(raw_o or "")
                e_p = raw_e.decode("utf-8", errors="replace") if isinstance(raw_e, bytes) else str(raw_e or "")
                heal_log.write_text(redact_aws_secrets(f"{o_p}\n{e_p}\n{exc}\n[ORCH-BATCH-01] Tier-2 self-heal attempt {attempt} timed out after {rem_to:.1f}s.\n"), encoding="utf-8")
            if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (g_post := subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, check=False)).returncode == 0 and g_post.stdout.strip():
                self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": "fatal", "reason": "read_only_plan_confinement_breach", "action": "abort_confinement_breach", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": "FATAL", "changes": [ln.strip() for ln in g_post.stdout.splitlines() if ln.strip()][:10]})
                print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=read_only_plan_confinement_breach"); return 1
            if mode_norm == "WRITE_COMMIT" and (repo_root / ".git").exists() and (not t_is_def or bool(t_spec["allowed_git_prefixes"]) or (orch_root / "config/agent_harness_contract.yaml").is_file() or any((repo_root / fp.rstrip("/")).exists() for fp in t_spec["forbidden_git_prefixes"])):
                try: self.assert_git_scope_confinement(repo_root, t_spec)
                except ValueError as scope_exc:
                    self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": "fatal", "reason": "target_scope_confinement_breach", "action": "abort_scope_confinement_breach", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": "FATAL", "changes": [str(scope_exc)]})
                    print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=target_scope_confinement_breach"); return 1
            gate_ok = False
            if phase_norm == "qa":
                qa_p = run_t_cmd(qa_full_cmd)
                gate_ok = qa_p.returncode == 0
                if not gate_ok: qa_rep_p = (t_root / "tmp/last_error_report.txt") if (t_root / "tmp/last_error_report.txt").is_file() else (repo_root / "tmp/last_error_report.txt"); err_txt, rep_err = (qa_p.stderr or qa_p.stdout), (qa_rep_p.read_text(encoding="utf-8", errors="replace") if qa_rep_p.is_file() else rep_err)
            elif phase_norm == "spawn":
                try: self.spawn_plan_from_report(batch_dir=bdir, seq=seq, report_path=rep_target, auto_start=False); gate_ok = True
                except (ValueError, RuntimeError) as exc: err_txt, gate_ok = str(exc), False
            elif phase_norm == "om_lint" and rep_target.is_file():
                lint_post = OmManagerTool(root_dir=t_root, ssot_dir=getattr(self, "ssot_dir", None), orchestrator_root=orch_root, repo_root=repo_root).lint_mission_text(rel_t, rep_target.read_text(encoding="utf-8", errors="replace"), preflight=False); gate_ok = lint_post == []
                if not gate_ok: err_txt = "\n".join(lint_post)
            elif phase_norm == "run" and rep_target.is_file() and (rep_txt := rep_target.read_text(encoding="utf-8", errors="replace")).strip():
                if mode_norm != "READ_ONLY_PLAN": plan_ok = True
                else:
                    try:
                        plan_ok = self.extract_auto_plan_manifest(rep_txt, root_dir=repo_root, default_target=eff_target, orchestrator_root=orch_root) is not None
                        if not plan_ok: err_txt = "[ORCH-BATCH-01] Fail-Fast: missing mandatory AUTO_PLAN_MANIFEST block."
                    except (ValueError, RuntimeError) as exc: plan_ok, err_txt = False, str(exc)
                log_ps = (heal_log, step_dir / "run_thinking.log", *([step_dir / "inv_thinking.log"] if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") else []))
                clean_logs = ["\n".join(ln for ln in (b.split("=================================\n", 1)[1] if "=================================\n" in b else b).rsplit("--- [USAGE FIN] ---", 1)[0].splitlines() if not ln.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")) for p in log_ps if p.is_file() for b in (p.read_text(encoding="utf-8", errors="replace"),)]
                eff_log = _AUTO_CONT_BLOCK_RE.sub("", "\n".join(clean_logs))
                has_close = "=== RAPPORT DE CLÔTURE ===" in eff_log or "[TÉLÉMÉTRIE FIN]" in eff_log or any(_CLOSURE_FRAG_RE.match(ln.strip()) for ln in eff_log.splitlines())
                gate_ok = bool(plan_ok and (has_close or t2_rc == 0))
            verdict = "RECOVERED" if gate_ok else ("EXHAUSTED" if attempt == eff_max else "RETRY")
            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": cls_info["category"], "reason": cls_info["reason"], "action": f"tier2_llm_attempt_{attempt}", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": verdict, "changes": [heal_log.name]})
            print(f"🩹 [AUTO-HEAL TIER-2] phase={phase_norm} seq={seq} attempt={attempt}/{eff_max} verdict={verdict}")
            if gate_ok: return 0
        return 1
