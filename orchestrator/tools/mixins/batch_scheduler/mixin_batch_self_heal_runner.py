# tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py
"""[ORCH-BATCH-01] Bounded Tier-1/Tier-2 self-healing runner with agy 1.5.30 flag order, EPERM 1x retry, and CLI hooks."""

import fcntl, json, os, subprocess, time, yaml
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from tools.agy_run_helpers import redact_aws_secrets
from tools.base_tool import now_brussels, parse_lot_from_name
from tools.batch_heal_helpers import check_git_porcelain_dirty, collect_heal_diagnostics, format_timeout_log, has_prior_tier1_spawn_event, lint_mission_report, read_fresh_target_error_report, run_agy_heal_pass, run_target_qa_cmd, snapshot_brain_conv_ids, verify_run_deliverable_closed
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
from tools.mixins.batch_scheduler.mixin_batch_exit_classifier import SELF_HEAL_ACTIVE_ENV, SELF_HEAL_EVENTS_FILENAME
from tools.mixins.batch_scheduler.mixin_batch_kv_telemetry import BatchKvTelemetryMixin
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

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
        raw_err = redact_aws_secrets((stderr_text or "").strip())
        raw_rep = redact_aws_secrets((error_report_text or "").strip() or (read_fresh_target_error_report(t_root, bdir) if phase_norm == "qa" else ""))
        err_excerpt = (raw_err[: _MAX_STDERR_CHARS - 16] + "\n...[truncated]") if len(raw_err) > _MAX_STDERR_CHARS else raw_err
        rep_excerpt = (raw_rep[: _MAX_REPORT_CHARS - 16] + "\n...[truncated]") if len(raw_rep) > _MAX_REPORT_CHARS else raw_rep
        qa_parts = [str(target_spec[k]).strip() for k in ("sync_headers_command", "tree_command", "qa_command", "smoke_command") if target_spec is not None and str(target_spec.get(k) or "").strip()]
        qa_goal = f"Fix QA failures reported below in target '{(target_spec or {}).get('name', DEFAULT_TARGET_NAME)}' so '{' && '.join(qa_parts) if qa_parts else 'make check-q'}' passes."
        goal_map = {
            "qa": qa_goal,
            "spawn": f"Fix AUTO_PLAN_MANIFEST in '{step_rel}/final_report.md' (between {AUTO_PLAN_START_MARKER} and {AUTO_PLAN_END_MARKER}) so extract_auto_plan_manifest and tools/batch_spawn_plan.py succeed.",
            "om_lint": "Fix canonical OM sections and unresolved placeholders so OmManagerTool.lint_mission_text reports 0 issues.",
            "run": f"Complete '{step_rel}/final_report.md' (with valid AUTO_PLAN_MANIFEST if READ_ONLY_PLAN) and emit the closure block ('=== RAPPORT DE CLÔTURE ===' / '[TÉLÉMÉTRIE FIN]').",
        }
        lines = [
            f"[ORCH-BATCH-01] Bounded Tier-2 Self-Healing Pass (attempt {int(attempt)}/{int(max_attempts)})",
            f"Context: phase={phase_norm} | mode={mode_norm} | seq={seq} | slug={slug} | exit_code={int(exit_code)} | step_dir={step_rel}",
            f"Objective: {goal_map.get(phase_norm, goal_map['run'])}",
            "SINGLE-WRITER CONTRACT: Strictly forbidden to create, write, append, or redirect into 'run_thinking.log' or 'inv_thinking.log'.",
        ]
        if not t_is_def and target_spec is not None:
            lines.append(f"TARGET SCOPE CONFINEMENT ({target_spec['name']}): Only mutate files under {target_spec['allowed_git_prefixes']} (root='{target_spec['root_rel']}'); zero edits outside target scope.")
        if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN"):
            lines.append(f"STRICT CONFINEMENT ({mode_norm}): ZERO mutations allowed on any Git-tracked file ('git status --porcelain' MUST remain empty). Only editing '{step_rel}/final_report.md' is permitted.")
        if err_excerpt: lines.extend(["", "=== STDERR / FAILURE DIAGNOSTIC ===", err_excerpt])
        if rep_excerpt: lines.extend(["", f"=== {'tmp/last_error_report.txt' if phase_norm == 'qa' else 'ERROR DIAGNOSTIC'} ===", rep_excerpt])
        return redact_aws_secrets("\n".join(lines) + "\n")

    @staticmethod
    def _append_self_heal_event(batch_dir: Path, event: Mapping[str, Any]) -> Path:
        """[ORCH-BATCH-01] Atomically appends a JSONL self-heal event under exclusive flock."""
        batch_dir.mkdir(parents=True, exist_ok=True); events_path = batch_dir / SELF_HEAL_EVENTS_FILENAME
        norm: Dict[str, Any] = {
            "ts_brussels": str(event.get("ts_brussels") or now_brussels().strftime("%Y-%m-%d %H:%M:%S")),
            "seq": str(event.get("seq") or ""), "phase": str(event.get("phase") or "").strip().lower(),
            "mode": str(event.get("mode") or "").strip().upper(), "tier": int(event.get("tier") or 0),
            "category": str(event.get("category") or "fatal"), "reason": redact_aws_secrets(str(event.get("reason") or "")),
            "action": redact_aws_secrets(str(event.get("action") or "noop")), "attempt": int(event.get("attempt") or 0),
            "max_attempts": int(event.get("max_attempts") or 0), "duration_s": round(max(0.0, float(event.get("duration_s") or 0.0)), 4),
            "verdict": str(event.get("verdict") or "FATAL"), "changes": [redact_aws_secrets(str(c)) for c in (event.get("changes") or [])],
        }
        with open(events_path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try: fh.write(json.dumps(norm, ensure_ascii=False) + "\n"); fh.flush(); os.fsync(fh.fileno())
            finally: fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return events_path

    @staticmethod
    def summarize_batch_self_heal(batch_dir: Path) -> Optional[str]:
        """[ORCH-BATCH-01] Renders concise T1/T2/AR self-heal telemetry summary line for batch-status."""
        if not (events_path := batch_dir / SELF_HEAL_EVENTS_FILENAME).is_file():
            return None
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
        start_wall, phase_norm, mode_norm = time.monotonic(), (phase or "").strip().lower(), (mode or "").strip().upper()
        if phase_norm not in _VALID_HEAL_PHASES:
            raise ValueError(f"[ORCH-BATCH-01] Unsupported self-heal phase '{phase}'; expected {_VALID_HEAL_PHASES}.")
        if mode_norm not in _VALID_HEAL_MODES:
            raise ValueError(f"[ORCH-BATCH-01] Unsupported self-heal mode '{mode}'; expected {_VALID_HEAL_MODES}.")
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        bdir = batch_dir if batch_dir.is_absolute() else (repo_root / batch_dir)
        p_doc = (yaml.safe_load((bdir / "batch_plan.yaml").read_text(encoding="utf-8", errors="replace")) or {}) if (bdir / "batch_plan.yaml").is_file() else {}
        eff_target = (target or "").strip() or str((p_doc.get("target") if isinstance(p_doc, dict) else "") or "").strip() or DEFAULT_TARGET_NAME
        t_spec = self.resolve_target_spec(repo_root, target_ref=eff_target, orchestrator_root=orch_root)
        t_root, t_is_def, t_container = Path(t_spec["root_dir"]), bool(t_spec["is_default"]), str(t_spec["docker_container"] or "").strip()
        t_pypath = (repo_root / t_spec["pythonpath_rel"]).resolve()
        qa_only_cmd = " && ".join(str(t_spec[k]).strip() for k in ("qa_command", "smoke_command") if str(t_spec.get(k) or "").strip())
        qa_full_cmd = " && ".join(str(t_spec[k]).strip() for k in ("sync_headers_command", "tree_command", "qa_command", "smoke_command") if str(t_spec.get(k) or "").strip())
        matched = sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir()) if bdir.is_dir() else []
        step_dir = matched[0] if matched else (bdir / f"{seq}__{slug}")
        rep_target = (target_path if target_path.is_absolute() else (repo_root / target_path)) if target_path is not None else (step_dir / "final_report.md")
        rep_res, t_root_res, root_res, s_res = rep_target.resolve(), t_root.resolve(), repo_root.resolve(), step_dir.resolve()
        step_rel = s_res.as_posix() if (not t_is_def and not t_container) else (s_res.relative_to(root_res).as_posix() if s_res.is_relative_to(root_res) else step_dir.as_posix())
        p_bid = str(p_doc.get("build_id") or "") if isinstance(p_doc, dict) else ""
        rel_t = rep_res.relative_to(t_root_res).as_posix() if rep_res.is_relative_to(t_root_res) else (rep_res.relative_to(root_res).as_posix() if rep_res.is_relative_to(root_res) else rep_target.as_posix())
        ssot_dir, tool_settings = getattr(self, "ssot_dir", None), getattr(self, "config", None)
        eff_max = self.resolve_self_heal_max_attempts(override=max_attempts, config=tool_settings)
        eff_to = AgySettingsMixin.resolve_batch_timeout("self_heal", override=heal_timeout, config=tool_settings)
        if os.environ.get(SELF_HEAL_ACTIVE_ENV, "").strip() == "1":
            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 0, "category": "fatal", "reason": "self_heal_recursion_guard", "action": "abort_recursion", "attempt": 0, "max_attempts": eff_max, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": []})
            print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=self_heal_recursion_guard"); return 1
        git_dirty = bool(mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and check_git_porcelain_dirty(repo_root))
        check_wc_scope = mode_norm == "WRITE_COMMIT" and (repo_root / ".git").exists() and (not t_is_def or bool(t_spec["allowed_git_prefixes"]) or (orch_root / "config/agent_harness_contract.yaml").is_file() or any((repo_root / fp.rstrip("/")).exists() for fp in t_spec["forbidden_git_prefixes"]))
        err_txt, rep_err = collect_heal_diagnostics(phase_norm=phase_norm, mode_norm=mode_norm, stderr_text=stderr_text, error_report_text=error_report_text, bdir=bdir, step_dir=step_dir, rep_target=rep_target, rel_target=rel_t, t_root=t_root, repo_root=repo_root, orch_root=orch_root, ssot_dir=ssot_dir, eff_target=eff_target, p_doc=p_doc, max_stderr_chars=_MAX_STDERR_CHARS, extract_manifest_fn=self.extract_auto_plan_manifest, read_queue_rows_fn=getattr(self, "read_queue_rows", None))
        _, _, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(run_model=run_model, effort=effort)
        cls_info = self.classify_premature_exit(phase=phase_norm, mode=mode_norm, exit_code=exit_code, stderr_text=err_txt, error_report_text=rep_err, git_dirty=git_dirty, attempt=0, max_attempts=eff_max)
        if cls_info["category"] == "recoverable_deterministic":
            if not (phase_norm == "spawn" and has_prior_tier1_spawn_event(bdir, seq)):
                t1_res = self.apply_tier1_deterministic_heal(phase=phase_norm, mode=mode_norm, batch_dir=bdir, seq=seq, target_path=rep_target if phase_norm in ("spawn", "om_lint") else None, stderr_text=err_txt, error_report_text=rep_err, target_spec=t_spec)
                if t1_res["healed"]:
                    if phase_norm == "run" and t1_res.get("action") == "transient_eperm_retry_1x":
                        rem_t1 = max(1.0, eff_to - (time.monotonic() - start_wall))
                        step_dir.mkdir(parents=True, exist_ok=True); eperm_log = step_dir / "heal_attempt1.log"
                        p_txt = self.build_self_heal_prompt(phase=phase_norm, mode=mode_norm, seq=seq, slug=slug, batch_dir=bdir, exit_code=exit_code, attempt=1, max_attempts=1, stderr_text=err_txt, error_report_text=rep_err, root_dir=repo_root, target_spec=t_spec)
                        pre_ids, pass_start_epoch = snapshot_brain_conv_ids(), time.time()
                        try: t1_rc = run_agy_heal_pass(p_txt, eperm_log, rem_t1, 1, eff_max, run_model=c_run_m, run_effort=c_run_e, target_root=t_root, target_pythonpath=t_pypath, target_container=t_container, tier2_runner=tier2_runner)
                        except (TimeoutError, subprocess.TimeoutExpired) as exc: t1_rc = 124; eperm_log.write_text(format_timeout_log(exc, "Tier-1 EPERM retry", rem_t1), encoding="utf-8")
                        BatchKvTelemetryMixin.capture_phase_kv_telemetry(step_dir, "heal_t1", p_txt, f"step_dir={step_rel}", build_id=p_bid, model=c_run_m, session_start_epoch=pass_start_epoch, pre_existing_ids=pre_ids)
                        if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (dirty := check_git_porcelain_dirty(repo_root)):
                            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 1, "category": "fatal", "reason": "read_only_plan_confinement_breach", "action": "abort_confinement_breach", "attempt": 1, "max_attempts": 1, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": dirty}); return 1
                        if check_wc_scope:
                            try: self.assert_git_scope_confinement(repo_root, t_spec)
                            except ValueError as scope_exc:
                                self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 1, "category": "fatal", "reason": "target_scope_confinement_breach", "action": "abort_scope_confinement_breach", "attempt": 1, "max_attempts": 1, "duration_s": time.monotonic() - start_wall, "verdict": "FATAL", "changes": [str(scope_exc)]})
                                print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=target_scope_confinement_breach"); return 1
                        if verify_run_deliverable_closed(rep_target, step_dir, eperm_log, mode_norm, t1_rc, repo_root=repo_root, eff_target=eff_target, orch_root=orch_root, extract_manifest_fn=self.extract_auto_plan_manifest)[0]:
                            return 0
                    elif phase_norm == "qa":
                        qa_p = run_target_qa_cmd(qa_only_cmd, t_root, t_pypath, t_container)
                        if qa_p.returncode == 0: return 0
                        err_txt, rep_err = (qa_p.stderr or qa_p.stdout), (read_fresh_target_error_report(t_root, bdir, p_doc=p_doc) or rep_err)
                    elif phase_norm == "spawn":
                        try: self.spawn_plan_from_report(batch_dir=bdir, seq=seq, report_path=rep_target, auto_start=False); return 0
                        except (ValueError, RuntimeError) as exc: err_txt = str(exc)
                    elif phase_norm == "om_lint" and rep_target.is_file():
                        if not (lint_post := lint_mission_report(t_root, ssot_dir, orch_root, repo_root, rel_t, rep_target)): return 0
                        err_txt = "\n".join(lint_post)
                cls_info = self.classify_premature_exit(phase=phase_norm, mode=mode_norm, exit_code=exit_code, stderr_text=err_txt, error_report_text=rep_err, git_dirty=git_dirty, attempt=0, max_attempts=eff_max)
            if cls_info["category"] == "recoverable_deterministic":
                cls_info["category"], cls_info["reason"] = ("recoverable_llm", "tier1_residual_escalated_to_llm") if eff_max > 0 else ("fatal", "self_heal_quota_exhausted")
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
            pre_ids, pass_start_epoch = snapshot_brain_conv_ids(), time.time()
            try: t2_rc = run_agy_heal_pass(prompt_txt, heal_log, rem_to, attempt, eff_max, run_model=c_run_m, run_effort=c_run_e, target_root=t_root, target_pythonpath=t_pypath, target_container=t_container, tier2_runner=tier2_runner)
            except (TimeoutError, subprocess.TimeoutExpired) as exc: t2_rc = 124; heal_log.write_text(format_timeout_log(exc, f"Tier-2 self-heal attempt {attempt}", rem_to), encoding="utf-8")
            BatchKvTelemetryMixin.capture_phase_kv_telemetry(step_dir, f"heal_t2_{attempt}", prompt_txt, f"step_dir={step_rel}", build_id=p_bid, model=c_run_m, session_start_epoch=pass_start_epoch, pre_existing_ids=pre_ids)
            if mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (dirty := check_git_porcelain_dirty(repo_root)):
                self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": "fatal", "reason": "read_only_plan_confinement_breach", "action": "abort_confinement_breach", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": "FATAL", "changes": dirty})
                print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=read_only_plan_confinement_breach"); return 1
            if check_wc_scope:
                try: self.assert_git_scope_confinement(repo_root, t_spec)
                except ValueError as scope_exc:
                    self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": "fatal", "reason": "target_scope_confinement_breach", "action": "abort_scope_confinement_breach", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": "FATAL", "changes": [str(scope_exc)]})
                    print(f"❌ [AUTO-HEAL FATAL] phase={phase_norm} seq={seq} reason=target_scope_confinement_breach"); return 1
            gate_ok = False
            if phase_norm == "qa":
                qa_p = run_target_qa_cmd(qa_full_cmd, t_root, t_pypath, t_container); gate_ok = qa_p.returncode == 0
                if not gate_ok:
                    err_txt, rep_err = (qa_p.stderr or qa_p.stdout), (read_fresh_target_error_report(t_root, bdir, p_doc=p_doc) or rep_err)
            elif phase_norm == "spawn":
                try: self.spawn_plan_from_report(batch_dir=bdir, seq=seq, report_path=rep_target, auto_start=False); gate_ok = True
                except (ValueError, RuntimeError) as exc: err_txt, gate_ok = str(exc), False
            elif phase_norm == "om_lint" and rep_target.is_file():
                lint_post = lint_mission_report(t_root, ssot_dir, orch_root, repo_root, rel_t, rep_target); gate_ok = lint_post == []
                if not gate_ok: err_txt = "\n".join(lint_post)
            elif phase_norm == "run":
                gate_ok, run_err = verify_run_deliverable_closed(rep_target, step_dir, heal_log, mode_norm, t2_rc, repo_root=repo_root, eff_target=eff_target, orch_root=orch_root, extract_manifest_fn=self.extract_auto_plan_manifest)
                if run_err: err_txt = run_err
            verdict = "RECOVERED" if gate_ok else ("EXHAUSTED" if attempt == eff_max else "RETRY")
            self._append_self_heal_event(bdir, {"seq": seq, "phase": phase_norm, "mode": mode_norm, "tier": 2, "category": cls_info["category"], "reason": cls_info["reason"], "action": f"tier2_llm_attempt_{attempt}", "attempt": attempt, "max_attempts": eff_max, "duration_s": time.monotonic() - t_att, "verdict": verdict, "changes": [heal_log.name]})
            print(f"🩹 [AUTO-HEAL TIER-2] phase={phase_norm} seq={seq} attempt={attempt}/{eff_max} verdict={verdict}")
            if gate_ok: return 0
        return 1
