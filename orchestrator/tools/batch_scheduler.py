#!/usr/bin/env python3
# tools/batch_scheduler.py
"""[ORCH-BATCH-01] Unified Autonomous Multi-Target Batch Auto-Queue Planner, FIFO Supervisor & Control CLI."""

import fcntl, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import pyarrow as pa, pyarrow.parquet as pq, yaml

from tools.base_tool import BaseCLITool, allocate_next_build_seq, format_ascii_table, format_build_id, now_brussels, parse_lot_from_name, resolve_orchestrator_root, resolve_repo_root
from tools.batch_scheduler_cli import build_arg_parser, main
from tools.mixins.batch_scheduler import BATCH_QUEUE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, STEP_LOG_FILES, VALID_QUEUE_STATUSES, AgyDockerExecMixin, AgyPromptContractMixin, AgyPtyFilterMixin, AgySettingsMixin, AgyUsageHygieneMixin, BatchAdminMixin, BatchArchiveMixin, BatchAutoSpawnMixin, BatchControlMixin, BatchDequeueDiagMixin, BatchErgonomicsMixin, BatchExitClassifierMixin, BatchGitCommitMixin, BatchHierarchyMixin, BatchKvTelemetryMixin, BatchMaterializerMixin, BatchPtyHealingMixin, BatchQueueMixin, BatchReportsMixin, BatchResumeRecoveryMixin, BatchRunsMixin, BatchSelfHealRunnerMixin, BatchSpawnGuardsMixin, BatchSsotPublishMixin, BatchTargetScopeMixin, BatchTelemetryMixin, BatchWorkerMixin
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
        if repo_root is not None: repo_p, r_lbl = Path(repo_root).resolve(), "Repository root"
        elif root_dir is not None: repo_p, r_lbl = Path(root_dir).resolve(), "Root"
        elif env_root := os.environ.get("GEO_ETL_BATCH_ROOT", "").strip():
            env_p = Path(env_root).resolve(); repo_p, r_lbl = (env_p.parent.parent if (env_p.name == "batches" and env_p.parent.name == "data") else env_p), ""
        else: repo_p, r_lbl = resolve_repo_root(orch_p), ""
        if r_lbl and not repo_p.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] {r_lbl} directory does not exist: '{repo_p.as_posix()}'.")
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

    def resolve_om_targets(self, om_targets_str: Optional[str], target_root: Optional[Path] = None, exclude_ids: Optional[Sequence[str]] = None) -> List[Tuple[str, str, Path]]:
        if om_targets_str is None: return []
        missions_dir = (Path(target_root) if target_root is not None else self.repo_root) / "docs/missions"
        if not missions_dir.is_dir(): raise FileNotFoundError(f"[ORCH-BATCH-01] Missions directory not found for om_targets: {missions_dir.as_posix()}")
        raw_parts = str(om_targets_str).split(","); resolved: List[Tuple[str, str, Path]] = []; seen: set[str] = set()
        if len(raw_parts) == 1 and raw_parts[0].strip().lower() == "all":
            excluded = {f"{int(str(tok).strip()):03d}" for tok in (exclude_ids or ()) if str(tok).strip().isdigit()}
            for p in sorted(missions_dir.glob("*.md"), key=lambda x: x.name):
                if not p.is_file() or (m := _MISSION_FILE_RE.match(p.name)) is None or not (1 <= int(m.group(1)) <= 49): continue
                if (src_id := m.group(1)) in seen: raise ValueError(f"[ORCH-BATCH-01] Duplicate generic OM prefix '{src_id}' for om_targets='all' in {missions_dir.as_posix()}.")
                seen.add(src_id)
                if src_id not in excluded: resolved.append((src_id, m.group(2), p))
            if not resolved: raise ValueError(f"[ORCH-BATCH-01] om_targets='all' matched 0 generic OM files (001..049) in {missions_dir.as_posix()}.")
            return sorted(resolved, key=lambda item: (int(item[0]), item[2].name))
        if any(p.strip().lower() == "all" for p in raw_parts): raise ValueError(f"[ORCH-BATCH-01] Invalid om_targets '{om_targets_str}': 'all' cannot be combined with other tokens or IDs.")
        for raw_tok in raw_parts:
            if not (tok := raw_tok.strip()) or not tok.isdigit() or not (1 <= int(tok) <= 49): raise ValueError(f"[ORCH-BATCH-01] Invalid om_targets token '{raw_tok}'. Expected pure digits in 001..049 or 'all'.")
            src_id = f"{int(tok):03d}"
            if src_id in seen: raise ValueError(f"[ORCH-BATCH-01] Duplicate om_targets ID '{src_id}'.")
            seen.add(src_id); matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file() and _MISSION_FILE_RE.match(p.name)]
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
        queue, target_runs = self.resolve_mission_queue(ids_str, target_root=t_root), (self.resolve_target_runs(runs_str, target_spec=t_spec) if t_spec["supports_etl_replay"] else [])
        resolved_omt = self.resolve_om_targets(om_targets, target_root=t_root, exclude_ids=[s for _, s, _, _ in queue]) if om_targets is not None else []
        eff_to, eff_ito = (AgySettingsMixin.resolve_batch_timeout("max", override=timeout) if timeout is not None else None), (AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout) if idle_timeout is not None else None)
        c_inv_m, _, c_run_m, _ = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        exp_inv, exp_run = (c_inv_m if ((inv_model and inv_model.strip()) or (model and model.strip())) else None), (c_run_m if ((run_model and run_model.strip()) or (model and model.strip())) else None)
        om_linter = OmManagerTool(root_dir=t_root, ssot_dir=self.ssot_dir, target=t_spec["name"], orchestrator_root=self.orchestrator_root, repo_root=self.repo_root)
        for _, _, _, src_path in queue: om_linter.lint_mission_file(src_path, preflight=True, spawn_depth=int(spawn_depth))
        enq_paths, enq_sha = self.snapshot_enqueued_missions(queue); mission_ids = ",".join(s for _, s, _, _ in queue)
        launch_cmd = self.build_batch_plan_command(mission_ids, exp_inv, exp_run, runs_str=(runs_str if t_spec["supports_etl_replay"] else None), target_runs=target_runs, effort=effort, timeout=eff_to, idle_timeout=eff_ito, target=t_spec["name"], om_targets=("all" if (om_targets is not None and str(om_targets).strip().lower() == "all") else ([m[0] for m in resolved_omt] or None)))
        batches_dir = self.repo_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path, spawned_pid, worker_pid = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet", None, None
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                q_rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                after_bid = str(self.resolve_batch_targets(after, rows=q_rows)[-1]["batch_id"]) if (after and after.strip()) else ""; worker_pid = self.get_active_worker_pid()
                if worker_pid is None: self._check_git_clean(); self._check_no_active_pid()
                if lot_minor_override is not None and int(lot_minor_override) < 0: raise ValueError(f"[ORCH-BATCH-01] lot_minor_override must be non-negative, got {lot_minor_override}.")
                p_bid = str(parent_batch_id or "").strip(); p_parsed = self.parse_lot_from_name(p_bid) if p_bid else None
                parent_lot = (p_parsed[0] if p_parsed is not None else next((int(r["lot"]) for r in q_rows if str(r.get("batch_id") or "") == p_bid), 0)) if (int(spawn_depth) > 0 and p_bid) else 0
                if int(spawn_depth) > 0 and parent_lot > 0:
                    lot_num = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows) if lot_override is not None else parent_lot
                    lot_minor = int(lot_minor_override) if lot_minor_override is not None else (self.detect_next_lot_minor(lot_num, q_rows=q_rows) if lot_num == parent_lot else 0)
                else: lot_num, lot_minor = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows), (int(lot_minor_override) if lot_minor_override is not None else 0)
                now_dt = now_brussels(); now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
                build_id = format_build_id(allocate_next_build_seq(q_rows, batches_dir=batches_dir), lot_num, lot_minor)
                batch_id = f"{build_id}__{t_spec['name']}__{now_dt.strftime('%Y%m%d_%H%M%S')}"; batch_dir, batch_path = batches_dir / batch_id, f"data/batches/{batch_id}"
                new_row: Dict[str, Any] = {"batch_id": batch_id, "lot": lot_num, "status": "QUEUED", "missions_count": len(queue), "mission_ids": mission_ids, "inv_model": c_inv_m, "run_model": c_run_m, "queued_at": now_iso, "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": batch_path, "launch_command": launch_cmd, "spawn_depth": int(spawn_depth), "fail_fast_lot": bool(fail_fast_lot), "parent_batch_id": str(parent_batch_id or ""), "lot_minor": lot_minor, "parent_lot": parent_lot, "queue_rank": 0.0, "commit_sha": "", "build_id": build_id, "enqueued_paths": enq_paths, "enqueued_sha256": enq_sha, "materialized": bool(materialize), "parent_report": str(parent_report_rel or ""), "parent_seq": str(parent_seq or "")}
                ordered_q = self.order_queue_rows(q_rows, insert_row=new_row, head=head, after_batch_id=after_bid or None); inserted_row = next(r for r in ordered_q if str(r["batch_id"]) == batch_id)
                if materialize: self.materialize_batch(inserted_row, live_build_id=build_id, validate_dequeue=False, update_queue=False)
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
                elif status == "RUNNING_RUN": r["started_at"], r["ended_at"], r["exit_code"] = r["started_at"] or now_iso, "", 0
                elif status in ("DONE", "FAILED", "ABORTED"):
                    r["started_at"], r["ended_at"] = r["started_at"] or now_iso, now_iso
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
            resumable = [r for r in rows if r["status"] in ("FAILED", "ABORTED")]; target = resumable[-1] if resumable else next((r for r in rows if r["status"] == "QUEUED"), None)
        if target is None: raise RuntimeError("[ORCH-BATCH-01] Fail-Fast: No FAILED, ABORTED or QUEUED batch found to resume.")
        if target["status"] in ("DONE", "CANCELLED", "ARCHIVED"): raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Cannot resume batch '{target['batch_id']}' with terminal status '{target['status']}'.")
        target_id, is_mat = str(target["batch_id"]), bool(target.get("materialized", True))
        batch_dir, state_path = self.repo_root / "data/batches" / target_id, self.repo_root / "data/batches" / target_id / "batch_state.parquet"
        if is_mat and (not batch_dir.is_dir() or not (batch_dir / "run_batch.sh").is_file() or not state_path.is_file()): raise FileNotFoundError(f"[ORCH-BATCH-01] Invalid or incomplete batch directory: {batch_dir.as_posix()}")
        if any(bool(v and v.strip()) for v in (model, inv_model, run_model, effort)):
            c_im, _, c_rm, _ = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort); has_im, has_rm = bool((inv_model and inv_model.strip()) or (model and model.strip())), bool((run_model and run_model.strip()) or (model and model.strip()))
            if state_path.is_file():
                s_rows = pq.read_table(state_path).to_pylist()
                for r in s_rows:
                    r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL); r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
                    if r["status"] != "DONE":
                        if has_im: r["inv_model"] = c_im
                        if has_rm: r["run_model"] = c_rm
                self.write_state_parquet_atomic(batch_dir, s_rows)
            if (plan_p := batch_dir / "batch_plan.yaml").is_file() and (has_im or has_rm) and isinstance((plan_doc := yaml.safe_load(plan_p.read_text(encoding="utf-8"))), dict):
                if has_im: plan_doc["inv_model"], plan_doc["explicit_inv_model"] = c_im, c_im
                if has_rm: plan_doc["run_model"], plan_doc["explicit_run_model"] = c_rm, c_rm
                (tmp_p := batch_dir / f"batch_plan.yaml.tmp.{os.getpid()}").write_text(yaml.safe_dump(plan_doc, sort_keys=False, allow_unicode=True), encoding="utf-8"); os.replace(tmp_p, plan_p)
            q_upd: Dict[str, Any] = {k: v for k, v, cond in (("inv_model", c_im, has_im), ("run_model", c_rm, has_rm)) if cond}
            if q_upd and not is_mat:
                lc = str(target.get("launch_command") or "").strip()
                for k, v in q_upd.items(): lc = re.sub(rf'\b{k}="[^"]*"', f'{k}="{v}"', lc) if re.search(rf'\b{k}="[^"]*"', lc) else f'{lc} {k}="{v}"'.strip()
                q_upd["launch_command"] = lc
            if q_upd: self.mutate_queue_row(target_id, updates=q_upd)
        if not bg: return self.run_worker_loop(start_batch_id=target_id, resume=True, reinv=reinv, model=model, effort=effort, inv_model=inv_model, run_model=run_model, timeout=eff_to, idle_timeout=eff_ito)
        pid = self.spawn_detached_worker(start_batch_id=target_id, resume=True, reinv=reinv, model=model, effort=effort, inv_model=inv_model, run_model=run_model, timeout=eff_to, idle_timeout=eff_ito)
        print(f"🚀 [BATCH RESUMED BG] Target={target_id} | Worker PID={pid} | Follow: make batch-tail"); return 0

    def execute(self, *args: Any, **kwargs: Any) -> Any: return self.plan_batch(*args, **kwargs)

__all__ = ["BATCH_QUEUE_SCHEMA", "BATCH_STATE_SCHEMA", "VALID_QUEUE_STATUSES", "BatchSchedulerTool", "DEFAULT_AGY_INV_MODEL", "DEFAULT_AGY_MODEL", "DEFAULT_AGY_RUN_MODEL", "STEP_LOG_FILES", "main"]
if __name__ == "__main__": sys.exit(main())
