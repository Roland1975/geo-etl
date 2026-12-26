# tools/mixins/batch_scheduler/mixin_batch_worker.py
"""[ORCH-BATCH-01] Detached FIFO batch queue supervisor worker with Fail-Fast, flock, 5A SHA capture, and 1x auto-resume."""

import fcntl, os, signal, subprocess, sys, time
from typing import Any, Dict, List, Optional
import pyarrow.parquet as pq
import yaml

from tools.agy_run_helpers import build_isolated_agy_env
from tools.base_tool import format_build_id, now_brussels, parse_build_seq
from tools.batch_heal_helpers import FAILURE_DIAGNOSIS_FILENAME, resolve_batch_target_root, write_failure_diagnosis
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_materializer import DEQUEUE_GUARD_ERROR_CODES
from tools.mixins.batch_scheduler.mixin_batch_resume_recovery import AUTO_RESUME_ACTIVE_ENV

_STRIP_MAKE_ENV_KEYS = frozenset({
    "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "MAKELEVEL", "id", "lot", "ids", "runs", "status", "out",
    "dry_run", "resume", "reinv", "bg", "model", "inv_model", "run_model", "effort", "head", "after",
    "timeout", "idle_timeout", "slug", "body", "from_lot", "dryrun", "file", "title", "keep_recent",
    "compact", "prune_orphans", "min_age_hours", "target", "om_targets",
})


class BatchWorkerMixin:
    """[ORCH-BATCH-01] Orthogonal mixin supervising sequential FIFO drainage, 5A SHA reconciliation, and bounded auto-resume."""

    def get_active_worker_pid(self: Any) -> Optional[int]:
        """[ORCH-BATCH-01] Returns live supervisor worker PID from data/batches/batch_active.pid, or None."""
        if os.environ.get("GEO_ETL_IGNORE_LIVE_WORKER", "").strip().lower() in ("1", "true", "yes"): return None
        pid_file = getattr(self, "repo_root", self.root_dir) / "data/batches/batch_active.pid"
        if not pid_file.is_file() or not (raw := pid_file.read_text(encoding="utf-8", errors="replace").strip()).isdigit(): return None
        pid = int(raw)
        try: os.kill(pid, 0); return pid
        except OSError: return None

    def _on_worker_signal(self: Any, _signum: int, _frame: Any) -> None:
        """[ORCH-BATCH-01] Handles SIGTERM by propagating graceful termination to the active child batch script."""
        self._worker_abort = True
        proc = getattr(self, "_active_child_proc", None)
        if proc is not None and proc.poll() is None:
            try: os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                try: proc.terminate()
                except OSError: pass

    def spawn_detached_worker(self: Any, start_batch_id: Optional[str] = None, resume: bool = False, reinv: bool = False, model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None) -> int:
        """[ORCH-BATCH-01] Spawns detached orchestrator worker process with isolated PYTHONPATH and --repo-root."""
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        batches_dir = repo_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        cmd: List[str] = [sys.executable, "-P", (orch_root / "tools/batch_scheduler.py").as_posix(), "--repo-root", str(repo_root), "--orchestrator-root", str(orch_root), "worker"]
        for flag, val in (("--start-id", start_batch_id), ("--model", model), ("--effort", effort), ("--inv-model", inv_model), ("--run-model", run_model)):
            if val: cmd.extend([flag, val])
        if resume: cmd.append("--resume")
        if reinv: cmd.append("--reinv")
        if timeout is not None: cmd.extend(["--timeout", str(AgySettingsMixin.resolve_batch_timeout("max", override=timeout))])
        if idle_timeout is not None: cmd.extend(["--idle-timeout", str(AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout))])
        env = {k: v for k, v in build_isolated_agy_env(root_dir=orch_root).items() if k not in _STRIP_MAKE_ENV_KEYS}
        with open(batches_dir / "batch_worker.log", "a", encoding="utf-8") as log_f:
            proc = subprocess.Popen(cmd, cwd=str(repo_root), env=env, stdin=subprocess.DEVNULL, stdout=log_f, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
        (batches_dir / "batch_active.pid").write_text(f"{proc.pid}\n", encoding="utf-8")
        return int(proc.pid)

    def run_worker_loop(self: Any, start_batch_id: Optional[str] = None, resume: bool = False, reinv: bool = False, model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None) -> int:
        """[ORCH-BATCH-01] Drains queued batches sequentially under exclusive flock with 5A SHA capture and 1x auto-resume."""
        if hasattr(signal, "SIGHUP"): signal.signal(signal.SIGHUP, signal.SIG_IGN)
        prev_sigterm = signal.getsignal(signal.SIGTERM); signal.signal(signal.SIGTERM, self._on_worker_signal)
        self._worker_abort, self._active_child_proc = False, None
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        batches_dir = repo_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        wlock_path, active_pid_path = batches_dir / "batch_worker.lock", batches_dir / "batch_active.pid"
        wlock_f = open(wlock_path, "a+", encoding="utf-8")
        try: fcntl.flock(wlock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            wlock_f.close(); signal.signal(signal.SIGTERM, prev_sigterm)
            raise RuntimeError("[ORCH-BATCH-01] Fail-Fast: Batch worker lock already held.") from exc
        my_pid, first_turn, final_rc = os.getpid(), True, 0
        pending_ar: Optional[Dict[str, Any]] = None
        ar_attempts: Dict[str, int] = {}; ar_sigs: Dict[str, str] = {}; lot_pre_heads: Dict[str, Optional[str]] = {}
        active_pid_path.write_text(f"{my_pid}\n", encoding="utf-8")
        try:
            while True:
                if self._worker_abort: final_rc = 130; break
                rows = self.read_queue_rows(ensure_exists=True)
                cur_ar, pending_ar, target = pending_ar, None, None
                if cur_ar is not None: target = next((r for r in rows if r["batch_id"] == cur_ar["batch_id"]), None)
                elif first_turn and start_batch_id:
                    target = next((r for r in rows if r["batch_id"] == start_batch_id), None)
                    if target is None: raise FileNotFoundError(f"[ORCH-BATCH-01] Start batch '{start_batch_id}' not found in queue.")
                else: target = next((r for r in rows if r["status"] == "QUEUED"), None)
                if target is None: break
                is_auto_resume = cur_ar is not None
                is_resume, is_reinv, use_ov = bool(is_auto_resume or (first_turn and resume)), bool(not is_auto_resume and first_turn and reinv), first_turn
                first_turn = False; batch_id = str(target["batch_id"])
                prev_status, prev_rc, prev_err = str(target.get("status") or ""), int(target.get("exit_code") or 0), str(target.get("error_reason") or "")
                batch_dir, now_iso = batches_dir / batch_id, now_brussels().strftime("%Y-%m-%d %H:%M:%S")
                script_path = batch_dir / "run_batch.sh"
                if not is_resume:
                    try: self._check_git_clean()
                    except RuntimeError as exc:
                        if hasattr(self, "write_dequeue_failure_artifacts"):
                            self.write_dequeue_failure_artifacts(batch_id, target, exc, error_code="preflight_failed_at_dequeue")
                        write_failure_diagnosis(batch_dir, target, exit_code=1, error_reason="git_dirty", repo_root=repo_root, target_root=resolve_batch_target_root(batch_dir, target, repo_root, getattr(self, "resolve_target_spec", None), orch_root), raw_error=str(exc), started_at=str(target.get("started_at") or now_iso), ended_at=now_iso)
                        self.mutate_queue_row(batch_id, updates={"status": "FAILED", "started_at": target.get("started_at") or now_iso, "ended_at": now_iso, "pid": 0, "exit_code": 1, "error_reason": "git_dirty"})
                        final_rc = 1; break
                rank_idx = next((i for i, r in enumerate(rows, start=1) if str(r["batch_id"]) == batch_id), 1)
                cur_bid, b_seq = str(target.get("build_id") or "").strip(), parse_build_seq(batch_id)
                live_build_id = cur_bid or format_build_id(b_seq if b_seq is not None else rank_idx, int(target["lot"]), int(target.get("lot_minor") or 0))
                if not bool(target.get("materialized", True)):
                    self._dequeue_diag_done_id: Optional[str] = None
                    try: self.materialize_batch(target, live_build_id=live_build_id)
                    except (ValueError, FileNotFoundError, RuntimeError) as exc:
                        row_snap = {**target, "build_id": live_build_id}
                        if getattr(self, "_dequeue_diag_done_id", None) != batch_id and hasattr(self, "write_dequeue_failure_artifacts"):
                            self.write_dequeue_failure_artifacts(batch_id, row_snap, exc)
                        eff_err = next((c for c in DEQUEUE_GUARD_ERROR_CODES if c in str(exc)), "") or "materialize_failed"
                        write_failure_diagnosis(batch_dir, row_snap, exit_code=1, error_reason=eff_err, repo_root=repo_root, target_root=resolve_batch_target_root(batch_dir, row_snap, repo_root, getattr(self, "resolve_target_spec", None), orch_root), raw_error=str(exc), started_at=str(target.get("started_at") or now_iso), ended_at=now_iso)
                        self.mutate_queue_row(batch_id, updates={"status": "FAILED", "started_at": target.get("started_at") or now_iso, "ended_at": now_iso, "pid": 0, "exit_code": 1, "error_reason": eff_err})
                        final_rc = 1; break
                if not script_path.is_file():
                    row_snap, miss_err = {**target, "build_id": live_build_id}, f"[ORCH-BATCH-01] missing_run_script: {script_path.as_posix()}"
                    if hasattr(self, "write_dequeue_failure_artifacts"):
                        self.write_dequeue_failure_artifacts(batch_id, row_snap, FileNotFoundError(miss_err), error_code="preflight_failed_at_dequeue")
                    write_failure_diagnosis(batch_dir, row_snap, exit_code=1, error_reason="missing_run_script", repo_root=repo_root, target_root=resolve_batch_target_root(batch_dir, row_snap, repo_root, getattr(self, "resolve_target_spec", None), orch_root), raw_error=miss_err, started_at=str(target.get("started_at") or now_iso), ended_at=now_iso)
                    self.mutate_queue_row(batch_id, updates={"status": "FAILED", "started_at": target.get("started_at") or now_iso, "ended_at": now_iso, "pid": 0, "exit_code": 1, "error_reason": "missing_run_script"})
                    final_rc = 1; break
                self.mutate_queue_row(batch_id, updates={"status": "RUNNING", "build_id": live_build_id, "started_at": now_iso, "ended_at": "", "duration_s": 0.0, "pid": my_pid, "exit_code": 0, "error_reason": ""})
                if (plan_p := batch_dir / "batch_plan.yaml").is_file() and isinstance((plan_doc := yaml.safe_load(plan_p.read_text(encoding="utf-8"))), dict):
                    plan_doc["build_id"] = live_build_id; tmp_plan = batch_dir / f"batch_plan.yaml.tmp.{my_pid}"
                    tmp_plan.write_text(yaml.safe_dump(plan_doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
                    os.replace(tmp_plan, plan_p); self.write_lot_context_md(batch_dir, plan_doc)
                if is_resume and (is_auto_resume or prev_status in ("FAILED", "ABORTED")):
                    ar_lbl = f"auto_resume_attempt_{cur_ar['attempt']}/{cur_ar['max_attempts']}" if cur_ar is not None else "manual_resume"
                    ar_rc = int(cur_ar["exit_code"]) if cur_ar is not None else (prev_rc or 1)
                    ar_err = str(cur_ar["error_reason"]) if cur_ar is not None else (prev_err or "batch_script_failed")
                    self.prepare_resume_context(batch_dir, {**target, "status": "FAILED" if is_auto_resume else prev_status}, attempt_label=ar_lbl, exit_code=ar_rc, error_reason=ar_err)
                elif not is_resume: self.clear_resume_contexts(batch_dir)
                env = {k: v for k, v in build_isolated_agy_env().items() if k not in _STRIP_MAKE_ENV_KEYS}
                env.update({"BATCH_SUPERVISED": "1", "BATCH_RESUME": "1" if is_resume else "0", "BATCH_REINV": "1" if is_reinv else "0", "BATCH_BUILD_ID": live_build_id, "GEO_ETL_BUILD_ID": live_build_id, "TZ": "Europe/Brussels"})
                if is_auto_resume: env[AUTO_RESUME_ACTIVE_ENV] = "1"
                if use_ov:
                    has_m, has_im, has_rm, has_ef = bool(model and model.strip()), bool(inv_model and inv_model.strip()), bool(run_model and run_model.strip()), bool(effort and effort.strip())
                    if has_m or has_im or has_rm or has_ef:
                        c_im, c_ie, c_rm, c_re = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
                        exp_eff = (effort or "").strip().lower()
                        eff_inv = exp_eff or (c_ie if c_im.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
                        eff_run = exp_eff or (c_re if c_rm.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
                        if has_m: env["BATCH_MODEL"] = c_im if not has_im else AgySettingsMixin.resolve_model_and_effort(model, effort)[0]
                        if has_im or has_m: env["BATCH_INV_MODEL"], env["BATCH_INV_EFFORT"] = c_im, eff_inv
                        elif has_ef: env["BATCH_INV_EFFORT"] = exp_eff
                        if has_rm or has_m: env["BATCH_RUN_MODEL"], env["BATCH_RUN_EFFORT"] = c_rm, eff_run
                        elif has_ef: env["BATCH_RUN_EFFORT"] = exp_eff
                        if has_ef: env["BATCH_EFFORT"] = exp_eff
                        elif has_m: env["BATCH_EFFORT"] = eff_inv
                    if timeout is not None: env["BATCH_TIMEOUT"] = str(AgySettingsMixin.resolve_batch_timeout("max", override=timeout))
                    if idle_timeout is not None: env["BATCH_IDLE_TIMEOUT"] = str(AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout))
                if batch_id not in lot_pre_heads:
                    pre_head: Optional[str] = None
                    if (repo_root / ".git").exists():
                        h_proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
                        if h_proc.returncode == 0 and h_proc.stdout.strip(): pre_head = h_proc.stdout.strip()
                    lot_pre_heads[batch_id] = pre_head
                master_log, log_mode, t_run_start = batch_dir / "batch_master.log", ("a" if is_resume else "w"), time.monotonic()
                with open(master_log, log_mode, encoding="utf-8") as log_f:
                    proc = subprocess.Popen(["bash", script_path.as_posix()], cwd=str(repo_root), env=env, stdin=subprocess.DEVNULL, stdout=log_f, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
                    self._active_child_proc = proc; rc = proc.wait(); self._active_child_proc = None
                ended_at = now_brussels().strftime("%Y-%m-%d %H:%M:%S")
                if self._worker_abort:
                    abort_rc = rc if rc else -15
                    self.mutate_queue_row(batch_id, updates={"status": "ABORTED", "ended_at": ended_at, "pid": 0, "exit_code": abort_rc, "error_reason": "stopped_by_user"})
                    self.reconcile_aborted_batch_state(batch_dir, ended_at=ended_at, exit_code=abort_rc); final_rc = 130; break
                if rc == 0:
                    self.clear_resume_contexts(batch_dir); (batch_dir / FAILURE_DIAGNOSIS_FILENAME).unlink(missing_ok=True)
                    if cur_ar is not None:
                        self._append_self_heal_event(batch_dir, {"seq": cur_ar["seq"], "phase": "auto_resume", "mode": cur_ar["mode"], "tier": 3, "category": "recoverable_llm", "reason": cur_ar["reason"], "action": f"worker_auto_resume_attempt_{cur_ar['attempt']}", "attempt": cur_ar["attempt"], "max_attempts": cur_ar["max_attempts"], "duration_s": time.monotonic() - t_run_start, "verdict": "RECOVERED", "changes": []})
                    self.mutate_queue_row(batch_id, updates={"status": "DONE", "ended_at": ended_at, "pid": 0, "exit_code": 0, "error_reason": ""})
                    reconciled_sha: Optional[str] = None
                    if (repo_root / ".git").exists() and (pre_h := lot_pre_heads.get(batch_id)):
                        st_p = subprocess.run(["git", "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
                        hd_p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
                        if st_p.returncode == 0 and not st_p.stdout.strip() and hd_p.returncode == 0 and hd_p.stdout.strip() and hd_p.stdout.strip() != pre_h:
                            sh_p = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=15, check=False)
                            if sh_p.returncode == 0 and sh_p.stdout.strip():
                                reconciled_sha = sh_p.stdout.strip()
                                if (state_p := batch_dir / "batch_state.parquet").is_file():
                                    s_rows = pq.read_table(state_p).to_pylist()
                                    done_rows = [r for r in s_rows if str(r.get("status") or "") == "DONE"]
                                    if done_rows and str(done_rows[-1].get("commit_sha") or "").strip() in ("", "NO_CHANGES"):
                                        done_rows[-1]["commit_sha"] = reconciled_sha; self.write_state_parquet_atomic(batch_dir, s_rows)
                    self.sync_queue_commit_sha(batch_id, batch_dir, commit_sha=reconciled_sha)
                    self.maybe_auto_publish_ssot(batch_id, batch_dir, pre_lot_head=lot_pre_heads.get(batch_id), build_id=live_build_id, master_log=master_log)
                    continue
                elig = self.evaluate_auto_resume_eligibility(batch_dir, target, exit_code=rc, error_reason="batch_script_failed", attempt_count=ar_attempts.get(batch_id, 0), prev_signature=ar_sigs.get(batch_id))
                if cur_ar is not None:
                    self._append_self_heal_event(batch_dir, {"seq": cur_ar["seq"], "phase": "auto_resume", "mode": cur_ar["mode"], "tier": 3, "category": "recoverable_llm" if elig["eligible"] else "fatal", "reason": cur_ar["reason"] if elig["eligible"] else elig["reason"], "action": f"worker_auto_resume_attempt_{cur_ar['attempt']}", "attempt": cur_ar["attempt"], "max_attempts": cur_ar["max_attempts"], "duration_s": time.monotonic() - t_run_start, "verdict": "RETRY" if elig["eligible"] else elig["verdict"], "changes": []})
                if elig["eligible"]:
                    ar_attempts[batch_id] = ar_attempts.get(batch_id, 0) + 1; ar_sigs[batch_id] = str(elig["failure_signature"])
                    pending_ar = {"batch_id": batch_id, "attempt": ar_attempts[batch_id], "max_attempts": int(elig["max_attempts"]), "seq": str(elig["seq"]), "mode": str(elig["mode"]), "reason": str(elig["reason"]), "exit_code": rc, "error_reason": "batch_script_failed"}
                    continue
                row_snap = {**target, "build_id": live_build_id, "started_at": now_iso}
                write_failure_diagnosis(batch_dir, row_snap, exit_code=rc, error_reason="batch_script_failed", repo_root=repo_root, target_root=resolve_batch_target_root(batch_dir, row_snap, repo_root, getattr(self, "resolve_target_spec", None), orch_root), started_at=now_iso, ended_at=ended_at)
                self.mutate_queue_row(batch_id, updates={"status": "FAILED", "ended_at": ended_at, "pid": 0, "exit_code": rc, "error_reason": "batch_script_failed"})
                (batch_dir / "batch.pid").unlink(missing_ok=True)
                self.reconcile_aborted_batch_state(batch_dir, ended_at=ended_at, exit_code=rc, target_status="FAILED"); final_rc = rc; break
        finally:
            signal.signal(signal.SIGTERM, prev_sigterm)
            if active_pid_path.is_file() and active_pid_path.read_text(encoding="utf-8", errors="replace").strip() == str(my_pid): active_pid_path.unlink(missing_ok=True)
            fcntl.flock(wlock_f.fileno(), fcntl.LOCK_UN); wlock_f.close()
        return final_rc
