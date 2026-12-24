#!/usr/bin/env python3
# tools/batch_scheduler.py
"""[ORCH-BATCH-01] Unified Autonomous Multi-Target Batch Auto-Queue Planner, FIFO Supervisor & Control CLI."""

import argparse, fcntl, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa, pyarrow.parquet as pq

from tools.base_tool import BaseCLITool, format_ascii_table, format_build_id, now_brussels, parse_lot_from_name, resolve_orchestrator_root, resolve_repo_root
from tools.mixins.batch_scheduler import BATCH_QUEUE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, DEFAULT_CONVERSATIONS_KEEP_RECENT, DEFAULT_TARGET_NAME, STEP_LOG_FILES, VALID_EFFORT_LEVELS, VALID_QUEUE_STATUSES, AgyDockerExecMixin, AgyPromptContractMixin, AgyPtyFilterMixin, AgySettingsMixin, AgyUsageHygieneMixin, BatchAdminMixin, BatchArchiveMixin, BatchAutoSpawnMixin, BatchControlMixin, BatchDequeueDiagMixin, BatchErgonomicsMixin, BatchExitClassifierMixin, BatchGitCommitMixin, BatchHierarchyMixin, BatchKvTelemetryMixin, BatchMaterializerMixin, BatchPtyHealingMixin, BatchQueueMixin, BatchReportsMixin, BatchResumeRecoveryMixin, BatchRunsMixin, BatchSelfHealRunnerMixin, BatchSpawnGuardsMixin, BatchSsotPublishMixin, BatchTargetScopeMixin, BatchTelemetryMixin, BatchWorkerMixin
from tools.om_manager import OmManagerTool

_MISSION_FILE_RE, _PENDING_OPTION1_ID = re.compile(r"^(\d{3})_([a-z0-9_]+)\.md$"), "__PENDING_OPTION1_BATCH_ID__"
BATCH_STATE_SCHEMA = pa.schema([("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()), ("inv_model", pa.string()), ("run_model", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32()), ("batch_path", pa.string()), ("launch_command", pa.string())])


class BatchSchedulerTool(AgyDockerExecMixin, AgyPromptContractMixin, AgyPtyFilterMixin, AgySettingsMixin, AgyUsageHygieneMixin, BatchTargetScopeMixin, BatchSsotPublishMixin, BatchResumeRecoveryMixin, BatchSelfHealRunnerMixin, BatchExitClassifierMixin, BatchGitCommitMixin, BatchHierarchyMixin, BatchMaterializerMixin, BatchDequeueDiagMixin, BatchAutoSpawnMixin, BatchSpawnGuardsMixin, BatchArchiveMixin, BatchErgonomicsMixin, BatchPtyHealingMixin, BatchAdminMixin, BatchReportsMixin, BatchControlMixin, BatchTelemetryMixin, BatchKvTelemetryMixin, BatchWorkerMixin, BatchQueueMixin, BatchRunsMixin, BaseCLITool):
    """[ORCH-BATCH-01] Plans, queues, supervises, resumes, cancels, and stops autonomous multi-target AGY batches."""

    def __init__(self, root_dir: Optional[Path] = None, config: Optional[Dict[str, Any]] = None, ssot_dir: Optional[Path] = None, orchestrator_root: Optional[Path] = None, repo_root: Optional[Path] = None) -> None:
        if orchestrator_root is not None:
            orch_p = Path(orchestrator_root).resolve()
            if not orch_p.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Orchestrator root directory does not exist: '{orch_p.as_posix()}'.")
        elif root_dir is not None and ((Path(root_dir) / "config/ini/orchestrator.ini").is_file() or (Path(root_dir) / "config/agent_harness_contract.yaml").is_file()): orch_p = Path(root_dir).resolve()
        else: orch_p = resolve_orchestrator_root()
        if repo_root is not None:
            repo_p = Path(repo_root).resolve()
            if not repo_p.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Repository root directory does not exist: '{repo_p.as_posix()}'.")
        elif root_dir is not None:
            repo_p = Path(root_dir).resolve()
            if not repo_p.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Root directory does not exist: '{repo_p.as_posix()}'.")
        elif env_root := os.environ.get("GEO_ETL_BATCH_ROOT", "").strip():
            env_p = Path(env_root).resolve(); repo_p = env_p.parent.parent if (env_p.name == "batches" and env_p.parent.name == "data") else env_p
        else: repo_p = resolve_repo_root(orch_p)
        if ssot_dir is None and (env_ssot := os.environ.get("GEO_ETL_SSOT_DIR", "").strip()): ssot_dir = Path(env_ssot)
        super().__init__(orchestrator_root=orch_p, repo_root=repo_p, config=config, ssot_dir=ssot_dir); self.root_dir = self.repo_root

    def detect_next_lot_number(self, lot_override: Optional[int] = None, q_rows: Optional[List[Dict[str, Any]]] = None) -> int:
        if lot_override is not None:
            if int(lot_override) <= 0: raise ValueError(f"[ORCH-BATCH-01] lot_override must be strictly positive, got {lot_override}.")
            return int(lot_override)
        batches_dir = self.repo_root / "data/batches"; found: List[int] = []
        if batches_dir.is_dir():
            scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
            found.extend(parsed[0] for root in scan_roots for pat in ("b*-lot*", "*_lot*") for d in root.glob(pat) if d.is_dir() and (parsed := parse_lot_from_name(d.name)) is not None)
            rows_src = q_rows if q_rows is not None else (pq.read_table(batches_dir / "batch_queue.parquet").to_pylist() if (batches_dir / "batch_queue.parquet").is_file() else [])
            found.extend(int(r["lot"]) for r in rows_src if r.get("lot") is not None)
        return max(found, default=0) + 1

    def resolve_mission_queue(self, ids_str: str, target_root: Optional[Path] = None) -> List[Tuple[str, str, str, Path]]:
        tokens = [t.strip() for t in (ids_str or "").split(",") if t.strip()]
        if not tokens: raise ValueError("[ORCH-BATCH-01] --ids must contain at least one mission ID (e.g. '001,002').")
        missions_dir = (Path(target_root) if target_root is not None else self.repo_root) / "docs/missions"
        if not missions_dir.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Missions directory not found: {missions_dir.as_posix()}")
        queue: List[Tuple[str, str, str, Path]] = []
        for idx, raw_tok in enumerate(tokens, start=1):
            if not raw_tok.isdigit() or not (1 <= int(raw_tok) <= 999): raise ValueError(f"[ORCH-BATCH-01] Invalid mission ID token '{raw_tok}'. Expected 1..999 number.")
            src_id = f"{int(raw_tok):03d}"
            matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file() and _MISSION_FILE_RE.match(p.name)]
            if len(matches) != 1 or (m := _MISSION_FILE_RE.match(matches[0].name)) is None: raise ValueError(f"[ORCH-BATCH-01] Expected exactly 1 mission file for ID '{src_id}' in {missions_dir.as_posix()}, found {len(matches)}.")
            queue.append((f"{idx:02d}", src_id, m.group(2), matches[0]))
        return queue

    def resolve_om_targets(self, om_targets_str: Optional[str], target_root: Optional[Path] = None) -> List[Tuple[str, str, Path]]:
        if om_targets_str is None: return []
        missions_dir = (Path(target_root) if target_root is not None else self.repo_root) / "docs/missions"
        if not missions_dir.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Missions directory not found for om_targets: {missions_dir.as_posix()}")
        resolved: List[Tuple[str, str, Path]] = []; seen: set[str] = set()
        for raw_tok in str(om_targets_str).split(","):
            tok = raw_tok.strip()
            if not tok or not tok.isdigit() or not (1 <= int(tok) <= 49): raise ValueError(f"[ORCH-BATCH-01] Invalid om_targets token '{raw_tok}'. Expected pure digits in 001..049.")
            src_id = f"{int(tok):03d}"
            if src_id in seen: raise ValueError(f"[ORCH-BATCH-01] Duplicate om_targets ID '{src_id}'.")
            seen.add(src_id)
            matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file() and _MISSION_FILE_RE.match(p.name)]
            if len(matches) != 1 or (m := _MISSION_FILE_RE.match(matches[0].name)) is None: raise ValueError(f"[ORCH-BATCH-01] Expected exactly 1 generic OM file for '{src_id}' in {missions_dir.as_posix()}, found {len(matches)}.")
            resolved.append((src_id, m.group(2), matches[0]))
        return resolved

    def _check_git_clean(self) -> None:
        res = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.repo_root), capture_output=True, text=True, check=False)
        if res.returncode != 0: raise RuntimeError(f"[ORCH-BATCH-01] Failed to inspect Git status: {res.stderr.strip()}")
        if res.stdout.strip(): raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Git working tree is not clean:\n{res.stdout.strip()}")

    def _check_no_active_pid(self) -> None:
        if (pid := self.get_active_worker_pid()) is not None: raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Active runner process already running (PID={pid} in data/batches/batch_active.pid).")

    def write_state_parquet_atomic(self, batch_dir: Path, rows: List[Dict[str, Any]]) -> Path:
        state_path, tmp_path = batch_dir / "batch_state.parquet", batch_dir / f"batch_state.parquet.tmp.{os.getpid()}"
        default_bp = f"data/batches/{batch_dir.parent.name}/{batch_dir.name}" if batch_dir.parent.name in ("_archive", "archived") else f"data/batches/{batch_dir.name}"
        default_cmd = (cmd_p.read_text(encoding="utf-8", errors="replace").strip() if (cmd_p := batch_dir / "batch_plan_command.txt").is_file() else "")
        norm_rows = [{**r, "inv_model": str(r.get("inv_model") or DEFAULT_AGY_INV_MODEL), "run_model": str(r.get("run_model") or DEFAULT_AGY_RUN_MODEL), "batch_path": str(r.get("batch_path") or default_bp), "launch_command": str(r.get("launch_command") or default_cmd)} for r in rows]
        pq.write_table(pa.Table.from_pylist(norm_rows, schema=BATCH_STATE_SCHEMA), tmp_path, compression="ZSTD"); os.replace(tmp_path, state_path); return state_path

    def plan_batch(self, ids_str: str, lot_override: Optional[int] = None, model: Optional[str] = None, runs_str: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, bg: bool = True, auto_start: bool = True, spawn_depth: int = 0, fail_fast_lot: bool = True, parent_batch_id: str = "", lot_minor_override: Optional[int] = None, parent_report_rel: str = "", parent_seq: str = "", head: bool = False, after: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None, materialize: bool = False, target: Optional[str] = None, om_targets: Optional[str] = None) -> Path:
        if head and bool(after and after.strip()): raise ValueError("[ORCH-BATCH-01] Fail-Fast: --head and --after are mutually exclusive.")
        t_spec = self.resolve_target_spec(self.repo_root, target_ref=target, orchestrator_root=self.orchestrator_root); t_root = Path(t_spec["root_dir"])
        resolved_omt = self.resolve_om_targets(om_targets, target_root=t_root) if om_targets is not None else []
        eff_to, eff_ito = (AgySettingsMixin.resolve_batch_timeout("max", override=timeout) if timeout is not None else None), (AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout) if idle_timeout is not None else None)
        c_inv_m, _, c_run_m, _ = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        queue, target_runs = self.resolve_mission_queue(ids_str, target_root=t_root), (self.resolve_target_runs(runs_str, target_spec=t_spec) if t_spec["supports_etl_replay"] else [])
        om_linter = OmManagerTool(root_dir=t_root, ssot_dir=self.ssot_dir, target=t_spec["name"], orchestrator_root=self.orchestrator_root, repo_root=self.repo_root)
        for _, _, _, src_path in queue: om_linter.lint_mission_file(src_path, preflight=True, spawn_depth=int(spawn_depth))
        enq_paths, enq_sha = self.snapshot_enqueued_missions(queue)
        mission_ids = ",".join(s for _, s, _, _ in queue)
        launch_cmd = self.build_batch_plan_command(mission_ids, c_inv_m, c_run_m, runs_str=(runs_str if t_spec["supports_etl_replay"] else None), target_runs=target_runs, effort=effort, timeout=eff_to, idle_timeout=eff_ito, target=t_spec["name"], om_targets=[m[0] for m in resolved_omt] or None)
        batches_dir = self.repo_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path, spawned_pid, worker_pid = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet", None, None
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                q_rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                after_bid = str(self.resolve_batch_targets(after, rows=q_rows)[-1]["batch_id"]) if (after and after.strip()) else ""
                worker_pid = self.get_active_worker_pid()
                if worker_pid is None: self._check_git_clean(); self._check_no_active_pid()
                if lot_minor_override is not None and int(lot_minor_override) < 0: raise ValueError(f"[ORCH-BATCH-01] lot_minor_override must be non-negative, got {lot_minor_override}.")
                p_bid = str(parent_batch_id or "").strip(); p_parsed = self.parse_lot_from_name(p_bid) if p_bid else None
                parent_lot = (p_parsed[0] if p_parsed is not None else next((int(r["lot"]) for r in q_rows if str(r.get("batch_id") or "") == p_bid), 0)) if (int(spawn_depth) > 0 and p_bid) else 0
                if int(spawn_depth) > 0 and parent_lot > 0:
                    lot_num = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows) if lot_override is not None else parent_lot
                    lot_minor = int(lot_minor_override) if lot_minor_override is not None else (self.detect_next_lot_minor(lot_num, q_rows=q_rows) if lot_num == parent_lot else 0)
                else: lot_num, lot_minor = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows), (int(lot_minor_override) if lot_minor_override is not None else 0)
                now_dt = now_brussels(); now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
                new_row: Dict[str, Any] = {"batch_id": _PENDING_OPTION1_ID, "lot": lot_num, "status": "QUEUED", "missions_count": len(queue), "mission_ids": mission_ids, "inv_model": c_inv_m, "run_model": c_run_m, "queued_at": now_iso, "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": "", "launch_command": launch_cmd, "spawn_depth": int(spawn_depth), "fail_fast_lot": bool(fail_fast_lot), "parent_batch_id": str(parent_batch_id or ""), "lot_minor": lot_minor, "parent_lot": parent_lot, "queue_rank": 0.0, "commit_sha": "", "build_id": "", "enqueued_paths": enq_paths, "enqueued_sha256": enq_sha, "materialized": bool(materialize), "parent_report": str(parent_report_rel or ""), "parent_seq": str(parent_seq or "")}
                ordered_q = self.order_queue_rows(q_rows, insert_row=new_row, head=head, after_batch_id=after_bid or None)
                q_rank_idx = next(i for i, r in enumerate(ordered_q, start=1) if str(r["batch_id"]) == _PENDING_OPTION1_ID)
                build_id = format_build_id(q_rank_idx, lot_num, lot_minor)
                batch_id = f"{build_id}__{t_spec['name']}__{now_dt.strftime('%Y%m%d_%H%M%S')}"
                batch_dir, batch_path = batches_dir / batch_id, f"data/batches/{batch_id}"
                ordered_q[q_rank_idx - 1].update({"batch_id": batch_id, "batch_path": batch_path, "build_id": build_id})
                if materialize: self.materialize_batch(ordered_q[q_rank_idx - 1], live_build_id=build_id, validate_dequeue=False, update_queue=False)
                self.write_queue_parquet_atomic(ordered_q)
                if auto_start and worker_pid is None and bg: spawned_pid = self.spawn_detached_worker()
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        mode_msg = f"started worker PID={spawned_pid}" if spawned_pid is not None else (f"queued behind active worker PID={worker_pid}" if worker_pid is not None else ("foreground run" if auto_start and not bg else "queued only"))
        print(f"📦 [BATCH PLANNED] {batch_id} ({len(queue)} mission(s), inv_model={c_inv_m}, run_model={c_run_m}, runs={len(target_runs)}, {mode_msg}) -> {batch_dir.as_posix()}")
        if auto_start and worker_pid is None and not bg: self.run_worker_loop()
        return batch_dir

    def update_step_state(self, batch_dir: Path, seq: str, status: str, exit_code: Optional[int] = None, commit_sha: Optional[str] = None) -> Path:
        state_path = batch_dir / "batch_state.parquet"
        if not state_path.is_file(): raise FileNotFoundError(f"[ORCH-BATCH-01] batch_state.parquet not found in {batch_dir.as_posix()}")
        rows, now_iso, matched = pq.read_table(state_path).to_pylist(), now_brussels().strftime("%Y-%m-%d %H:%M:%S"), False
        for r in rows:
            r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL); r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
            if r["seq"] == seq:
                matched = True
                if status == "RUNNING_INV": r["started_at"], r["ended_at"], r["duration_s"], r["exit_code"] = now_iso, "", 0.0, 0
                elif status == "RUNNING_RUN":
                    if not r["started_at"]: r["started_at"] = now_iso
                    r["ended_at"], r["exit_code"] = "", 0
                elif status in ("DONE", "FAILED", "ABORTED"):
                    if not r["started_at"]: r["started_at"] = now_iso
                    r["ended_at"] = now_iso
                    r["duration_s"] = round(max(0.0, (datetime.strptime(now_iso, "%Y-%m-%d %H:%M:%S") - datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S")).total_seconds()), 2)
                    r["exit_code"] = int(exit_code) if exit_code is not None else (-15 if status == "ABORTED" else (1 if status == "FAILED" else 0))
                    if commit_sha is not None: r["commit_sha"] = str(commit_sha)
                r["status"] = status
        if not matched: raise ValueError(f"[ORCH-BATCH-01] Sequence '{seq}' not found in {state_path.as_posix()}")
        self.write_state_parquet_atomic(batch_dir, rows)
        t_rows: List[Tuple[str, ...]] = [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), self.resolve_om_type(batch_dir, step_row=r), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["commit_sha"]), str(r["exit_code"])) for r in rows]
        print(format_ascii_table(("SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "COMMIT", "EXIT"), t_rows)); return state_path

    def resume_batch(self, batch_id: Optional[str] = None, reinv: bool = False, bg: bool = True, model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None) -> int:
        eff_to, eff_ito = (AgySettingsMixin.resolve_batch_timeout("max", override=timeout) if timeout is not None else None), (AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout) if idle_timeout is not None else None)
        if (active_pid := self.get_active_worker_pid()) is not None: raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Active batch worker already running (PID={active_pid}).")
        self._check_no_active_pid(); rows = self.read_queue_rows(ensure_exists=True); target: Optional[Dict[str, Any]] = None
        if batch_id and batch_id.strip():
            try: targets = self.resolve_batch_targets(batch_id, rows=rows)
            except ValueError as exc:
                if "matched 0" in str(exc): raise FileNotFoundError(f"[ORCH-BATCH-01] Batch '{batch_id}' not found in batch_queue.parquet.") from exc
                raise ValueError(str(exc) if "[ORCH-BATCH-01]" in str(exc) else f"[ORCH-BATCH-01] {exc}") from exc
            target = targets[0] if len(targets) == 1 else next((r for r in targets if r["status"] not in ("DONE", "CANCELLED", "ARCHIVED")), targets[0])
        else:
            resumable = [r for r in rows if r["status"] in ("FAILED", "ABORTED")]
            target = resumable[-1] if resumable else next((r for r in rows if r["status"] == "QUEUED"), None)
            if target is None: raise RuntimeError("[ORCH-BATCH-01] Fail-Fast: No FAILED, ABORTED or QUEUED batch found to resume.")
        if target["status"] in ("DONE", "CANCELLED", "ARCHIVED"): raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Cannot resume batch '{target['batch_id']}' with terminal status '{target['status']}'.")
        target_id, is_mat = str(target["batch_id"]), bool(target.get("materialized", True))
        batch_dir, state_path = self.repo_root / "data/batches" / target_id, self.repo_root / "data/batches" / target_id / "batch_state.parquet"
        if is_mat and (not batch_dir.is_dir() or not (batch_dir / "run_batch.sh").is_file() or not state_path.is_file()): raise FileNotFoundError(f"[ORCH-BATCH-01] Invalid or incomplete batch directory: {batch_dir.as_posix()}")
        if any(bool(v and v.strip()) for v in (model, inv_model, run_model, effort)):
            c_im, _, c_rm, _ = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
            if state_path.is_file():
                s_rows = pq.read_table(state_path).to_pylist()
                for r in s_rows:
                    r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL); r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
                    if r["status"] != "DONE":
                        if inv_model or model: r["inv_model"] = c_im
                        if run_model or model: r["run_model"] = c_rm
                self.write_state_parquet_atomic(batch_dir, s_rows)
            if q_upd := {k: v for k, v, cond in (("inv_model", c_im, inv_model or model), ("run_model", c_rm, run_model or model)) if cond}: self.mutate_queue_row(target_id, updates=q_upd)
        if bg:
            pid = self.spawn_detached_worker(start_batch_id=target_id, resume=True, reinv=reinv, model=model, effort=effort, inv_model=inv_model, run_model=run_model, timeout=eff_to, idle_timeout=eff_ito)
            print(f"🚀 [BATCH RESUMED BG] Target={target_id} | Worker PID={pid} | Follow: make batch-tail"); return 0
        return self.run_worker_loop(start_batch_id=target_id, resume=True, reinv=reinv, model=model, effort=effort, inv_model=inv_model, run_model=run_model, timeout=eff_to, idle_timeout=eff_ito)

    def execute(self, *args: Any, **kwargs: Any) -> Any: return self.plan_batch(*args, **kwargs)


def main(argv: Optional[List[str]] = None) -> int:
    """[ORCH-BATCH-01] CLI entry point for batch planning, FIFO supervision, self-healing, and target scope checks."""
    raw_argv, parser = (list(sys.argv[1:]) if argv is None else list(argv)), argparse.ArgumentParser(description="[ORCH-BATCH-01] Unified Autonomous Multi-Target Batch Scheduler & Controller.")
    parser.add_argument("--archive-lots", default=None, type=str); parser.add_argument("--dry-run", action="store_true"); parser.add_argument("--ssot-dir", dest="ssot_dir", default=None, type=str); parser.add_argument("--repo-root", dest="repo_root", default=None, type=str); parser.add_argument("--orchestrator-root", dest="orchestrator_root", default=None, type=str); sub = parser.add_subparsers(dest="cmd", required=False)
    p_plan = sub.add_parser("plan"); p_plan.add_argument("--ids", required=True, type=str); p_plan.add_argument("--lot", default=None, type=int); p_plan.add_argument("--runs", default=None, type=str); p_plan.add_argument("--no-start", action="store_true"); p_plan.add_argument("--head", action="store_true"); p_plan.add_argument("--after", default=None, type=str); p_plan.add_argument("--target", default=DEFAULT_TARGET_NAME, type=str); p_plan.add_argument("--om-targets", dest="om_targets", default=None, type=str)
    p_res = sub.add_parser("resume"); p_res.add_argument("--id", "--lot", dest="id", default=None, type=str); p_res.add_argument("--reinv", action="store_true"); p_wrk = sub.add_parser("worker"); p_wrk.add_argument("--start-id", default=None, type=str); p_wrk.add_argument("--resume", action="store_true"); p_wrk.add_argument("--reinv", action="store_true")
    for sp in (p_plan, p_res, p_wrk): sp.add_argument("--model", default=None, type=str); sp.add_argument("--inv-model", default=None, type=str); sp.add_argument("--run-model", default=None, type=str); sp.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str); sp.add_argument("--timeout", default=None, type=float); sp.add_argument("--idle-timeout", default=None, type=float); sp.add_argument("--ssot-dir", dest="ssot_dir", default=argparse.SUPPRESS, type=str)
    for sp in (p_plan, p_res): sp.add_argument("--bg", dest="bg", action="store_true", default=True); sp.add_argument("--fg", dest="bg", action="store_false")
    p_can = sub.add_parser("cancel"); p_can.add_argument("--id", "--lot", dest="id", required=True, type=str); p_stop = sub.add_parser("stop"); p_stop.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_bu = sub.add_parser("update"); p_bu.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_bu.add_argument("--status", required=True, type=str)
    p_bd = sub.add_parser("delete"); p_bd.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_arc = sub.add_parser("archive"); p_arc.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_arc.add_argument("--dry-run", action="store_true"); p_st = sub.add_parser("status"); p_st.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_rl = sub.add_parser("resolve-log"); p_rl.add_argument("--id", "--lot", dest="id", default=None, type=str)
    p_fc = sub.add_parser("format-commit"); p_fc.add_argument("--batch-dir", required=True, type=str); p_fc.add_argument("--slug", required=True, type=str); p_fc.add_argument("--type", dest="commit_type", default=None, type=str); p_fc.add_argument("--scope", default=None, type=str); p_fc.add_argument("--target", default=None, type=str); p_exp = sub.add_parser("export-reports"); p_exp.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_exp.add_argument("--output", default=None, type=str)
    p_upd = sub.add_parser("update-state"); p_upd.add_argument("--batch-dir", required=True, type=str); p_upd.add_argument("--seq", required=True, type=str); p_upd.add_argument("--status", required=True, choices=("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED", "ABORTED")); p_upd.add_argument("--exit-code", default=None, type=int); p_upd.add_argument("--commit-sha", default=None, type=str)
    p_heal = sub.add_parser("heal"); p_heal.add_argument("--batch-dir", required=True, type=str); p_heal.add_argument("--seq", required=True, type=str); p_heal.add_argument("--slug", required=True, type=str); p_heal.add_argument("--phase", required=True, choices=("run", "qa", "spawn", "om_lint")); p_heal.add_argument("--mode", required=True, choices=("WRITE_COMMIT", "READ_ONLY_PLAN", "READ_ONLY")); p_heal.add_argument("--exit-code", required=True, type=int); p_heal.add_argument("--stderr", default="", type=str); p_heal.add_argument("--run-model", default=None, type=str); p_heal.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str); p_heal.add_argument("--max-attempts", default=None, type=int); p_heal.add_argument("--timeout", default=None, type=float); p_heal.add_argument("--target", default=None, type=str)
    p_cln = sub.add_parser("agy-clean"); p_cln.add_argument("--keep-recent", default=DEFAULT_CONVERSATIONS_KEEP_RECENT, type=int); p_cln.add_argument("--compact", action="store_true"); p_cln.add_argument("--dry-run", action="store_true"); p_cs = sub.add_parser("check-scope"); p_cs.add_argument("--target", default=DEFAULT_TARGET_NAME, type=str); p_cs.add_argument("--from-head", dest="from_head", default=None, type=str); p_cs.add_argument("--to-head", dest="to_head", default="HEAD", type=str)
    for sp in (p_plan, p_res, p_wrk, p_can, p_stop, p_bu, p_bd, p_arc, p_st, p_rl, p_fc, p_exp, p_upd, p_heal, p_cln, p_cs): sp.add_argument("--repo-root", dest="repo_root", default=argparse.SUPPRESS, type=str); sp.add_argument("--orchestrator-root", dest="orchestrator_root", default=argparse.SUPPRESS, type=str)
    args = parser.parse_args(raw_argv); tool = BatchSchedulerTool(ssot_dir=Path(args.ssot_dir) if args.ssot_dir else None, repo_root=Path(args.repo_root) if args.repo_root else None, orchestrator_root=Path(args.orchestrator_root) if args.orchestrator_root else None)
    if args.archive_lots or args.cmd == "archive": tool.archive_batches(args.archive_lots or args.lot, dry_run=args.dry_run); return 0
    if not args.cmd: parser.error("the following arguments are required: cmd or --archive-lots")
    if args.cmd == "plan": tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, bg=args.bg, auto_start=not args.no_start, head=args.head, after=args.after, timeout=args.timeout, idle_timeout=args.idle_timeout, target=args.target, om_targets=args.om_targets); return 0
    if args.cmd == "resume": return tool.resume_batch(batch_id=args.id, reinv=args.reinv, bg=args.bg, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout)
    if args.cmd == "worker": return tool.run_worker_loop(start_batch_id=args.start_id, resume=args.resume, reinv=args.reinv, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout)
    if args.cmd == "cancel": c = tool.cancel_batch(args.id); print(f"🗑️ [BATCH CANCELLED] {c['batch_id']} (lot{c['lot']}.{int(c.get('lot_minor') or 0)})" if "batch_id" in c else f"🗑️ [BATCHES CANCELLED] {c['count']} lot(s): {', '.join(c['batch_ids'])}"); return 0
    if args.cmd == "update": tool.update_batch_status(args.lot, args.status); return 0
    if args.cmd == "delete": tool.delete_batch(args.lot); return 0
    if args.cmd == "stop": pid = tool.stop_active_batch(lot_query=args.lot); print(f"🛑 [BATCH STOPPED] Terminated active worker PID={pid}" if pid is not None else (f"⚪ [BATCH STOPPED] Reconciled target '{args.lot}' without interrupting unrelated worker." if args.lot else "⚪ [BATCH STOPPED] No active worker PID; reconciled stale RUNNING states.")); return 0
    if args.cmd == "status": print(tool.render_batch_status(lot_query=args.lot)); return 0
    if args.cmd == "resolve-log": log_p, root_r = tool.resolve_batch_log_path(args.id).resolve(), tool.repo_root.resolve(); print(log_p.as_posix() if os.environ.get("GEO_ETL_BATCH_ROOT", "").strip() else (log_p.relative_to(root_r).as_posix() if log_p.is_relative_to(root_r) else log_p.as_posix())); return 0
    if args.cmd == "export-reports": res = tool.export_batch_reports(lot_query=args.lot, output_path=args.output); print(f"📦 [BATCH REPORTS EXPORTED] lots={res['lots_count']} | reports={res['reports_found']}/{res['missions_total']} (missing={res['reports_missing']}) -> {res['output_path']}"); return 0
    if args.cmd == "format-commit": print(tool.format_lot_commit_message(Path(args.batch_dir), args.slug, commit_type=args.commit_type, scope=args.scope, target=args.target)); return 0
    if args.cmd == "heal": tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root); return tool.run_self_heal_recovery(Path(args.batch_dir), args.seq, args.slug, args.phase, args.mode, args.exit_code, stderr_text=args.stderr, run_model=args.run_model, effort=args.effort, max_attempts=args.max_attempts, heal_timeout=args.timeout, target=args.target)
    if args.cmd == "check-scope": t_spec = tool.resolve_target_spec(tool.repo_root, target_ref=args.target, orchestrator_root=tool.orchestrator_root); dirty = tool.assert_git_scope_confinement(tool.repo_root, t_spec, from_head=args.from_head, to_head=args.to_head); print(f"✅ [SCOPE OK] target={t_spec['name']} ({len(dirty)} dirty file(s))"); return 0
    if args.cmd == "agy-clean": r = tool.run_conversations_hygiene(keep_recent=args.keep_recent, compact=args.compact, dry_run=args.dry_run); detail = (f"{r['message']} | cmds={'; '.join(' '.join(c) for c in r['commands'])}" if r["dry_run"] else (f"{r['message']} | stdout={r['stdout']}" if r["stdout"] else str(r["message"]))); print(f"🧹 [AGY-CLEAN] status={r['status']} | keep_recent={r['keep_recent']} | compact={r['compact']} | dry_run={r['dry_run']} | {detail}"); return 0
    tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha); return 0

__all__ = ["BATCH_QUEUE_SCHEMA", "BATCH_STATE_SCHEMA", "VALID_QUEUE_STATUSES", "BatchSchedulerTool", "DEFAULT_AGY_INV_MODEL", "DEFAULT_AGY_MODEL", "DEFAULT_AGY_RUN_MODEL", "STEP_LOG_FILES", "main"]
if __name__ == "__main__": sys.exit(main())
