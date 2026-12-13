#!/usr/bin/env python3
# tools/batch_scheduler.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Unified Batch Auto-Queue Planner, FIFO Supervisor, Control CLI & State Tracker."""

import argparse, fcntl, hashlib, os, re, shutil, subprocess, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa, pyarrow.parquet as pq, yaml
sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_logging_cli import now_brussels
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.om_manager import OmManagerTool
from tools.mixins.batch_scheduler import BATCH_QUEUE_SCHEMA, DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_MODEL, DEFAULT_AGY_RUN_MODEL, DEFAULT_CONVERSATIONS_KEEP_RECENT, VALID_EFFORT_LEVELS, VALID_QUEUE_STATUSES, AgyPromptContractMixin, AgySettingsMixin, AgyUsageHygieneMixin, BatchAdminMixin, BatchArchiveMixin, BatchAutoSpawnMixin, BatchControlMixin, BatchErgonomicsMixin, BatchExitClassifierMixin, BatchGitCommitMixin, BatchHierarchyMixin, BatchPtyHealingMixin, BatchQueueMixin, BatchReportsMixin, BatchRunsMixin, BatchSelfHealRunnerMixin, BatchSpawnGuardsMixin, BatchWorkerMixin
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_PROMPT_SUFFIX, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
STEP_LOG_FILES, _MISSION_FILE_RE, _LOT_DIR_RE = ("inv_raw.log", "inv_thinking.log", "run_raw.log", "run_thinking.log"), re.compile(r"^(\d{3})_([a-z0-9_]+)\.md$"), re.compile(r"_lot(\d+)(?:\.(\d+))?$")
BATCH_STATE_SCHEMA = pa.schema([("seq", pa.string()), ("source_id", pa.string()), ("slug", pa.string()), ("status", pa.string()), ("inv_model", pa.string()), ("run_model", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()), ("duration_s", pa.float64()), ("commit_sha", pa.string()), ("exit_code", pa.int32()), ("batch_path", pa.string()), ("launch_command", pa.string())])

class BatchSchedulerTool(AgyUsageHygieneMixin, BatchSelfHealRunnerMixin, BatchExitClassifierMixin, BatchGitCommitMixin, BatchHierarchyMixin, BatchAutoSpawnMixin, BatchSpawnGuardsMixin, BatchArchiveMixin, BatchErgonomicsMixin, BatchPtyHealingMixin, BatchAdminMixin, BatchReportsMixin, BatchControlMixin, BatchWorkerMixin, BatchQueueMixin, BatchRunsMixin, BaseCLITool):
    """[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Plans, queues, supervises, resumes, cancels and stops AGY batches."""
    def __init__(self, root_dir: Optional[Path] = None, config: Optional[Dict[str, Any]] = None) -> None:
        if root_dir is None and (env_root := os.environ.get("GEO_ETL_BATCH_ROOT", "").strip()):
            env_p = Path(env_root); root_dir = env_p.parent.parent if env_p.name == "batches" and env_p.parent.name == "data" else env_p
        super().__init__(root_dir=root_dir or Path("."), config=config)
    def detect_next_lot_number(self, lot_override: Optional[int] = None, q_rows: Optional[List[Dict[str, Any]]] = None) -> int:
        if lot_override is not None:
            if int(lot_override) <= 0: raise ValueError(f"[TOOL-DEVEX-04] lot_override must be strictly positive, got {lot_override}.")
            return int(lot_override)
        batches_dir = self.root_dir / "data/batches"; found: List[int] = []
        if batches_dir.is_dir():
            scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
            found.extend(int(m.group(1)) for root in scan_roots for d in root.glob("*_lot*") if d.is_dir() and (m := _LOT_DIR_RE.search(d.name)) is not None)
            rows_src = q_rows if q_rows is not None else (pq.read_table(batches_dir / "batch_queue.parquet").to_pylist() if (batches_dir / "batch_queue.parquet").is_file() else [])
            found.extend(int(r["lot"]) for r in rows_src if r.get("lot") is not None)
        return max(found, default=0) + 1
    def resolve_mission_queue(self, ids_str: str) -> List[Tuple[str, str, str, Path]]:
        tokens = [t.strip() for t in (ids_str or "").split(",") if t.strip()]
        if not tokens: raise ValueError("[TOOL-DEVEX-04] --ids must contain at least one mission ID (e.g. '001,002').")
        missions_dir = self.root_dir / "docs/missions"
        if not missions_dir.is_dir(): raise FileNotFoundError(f"[TOOL-DEVEX-04] Missions directory not found: {missions_dir.as_posix()}")
        queue: List[Tuple[str, str, str, Path]] = []
        for idx, raw_tok in enumerate(tokens, start=1):
            if not raw_tok.isdigit() or not (1 <= int(raw_tok) <= 999): raise ValueError(f"[TOOL-DEVEX-04] Invalid mission ID token '{raw_tok}'. Expected 1..999 number.")
            src_id = f"{int(raw_tok):03d}"
            matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file() and _MISSION_FILE_RE.match(p.name)]
            if len(matches) != 1: raise ValueError(f"[TOOL-DEVEX-04] Expected exactly 1 mission file for ID '{src_id}' in {missions_dir.as_posix()}, found {len(matches)}.")
            m = _MISSION_FILE_RE.match(matches[0].name)
            if m is None: raise ValueError(f"[TOOL-DEVEX-04] Mission filename '{matches[0].name}' violates '<XXX>_<slug>.md' pattern.")
            queue.append((f"{idx:02d}", src_id, m.group(2), matches[0]))
        return queue
    def _check_git_clean(self) -> None:
        res = subprocess.run(["git", "status", "--porcelain"], cwd=str(self.root_dir), capture_output=True, text=True, check=False)
        if res.returncode != 0: raise RuntimeError(f"[TOOL-DEVEX-04] Failed to inspect Git status: {res.stderr.strip()}")
        if res.stdout.strip(): raise RuntimeError(f"[TOOL-DEVEX-04] Fail-Fast: Git working tree is not clean:\n{res.stdout.strip()}")
    def _check_no_active_pid(self) -> None:
        if (pid := self.get_active_worker_pid()) is not None: raise RuntimeError(f"[TOOL-DEVEX-04] Fail-Fast: Active runner process already running (PID={pid} in data/batches/batch_active.pid).")
    def write_state_parquet_atomic(self, batch_dir: Path, rows: List[Dict[str, Any]]) -> Path:
        state_path, tmp_path = batch_dir / "batch_state.parquet", batch_dir / "batch_state.parquet.tmp"
        default_bp = f"data/batches/{batch_dir.parent.name}/{batch_dir.name}" if batch_dir.parent.name in ("_archive", "archived") else f"data/batches/{batch_dir.name}"
        default_cmd = (cmd_p.read_text(encoding="utf-8", errors="replace").strip() if (cmd_p := batch_dir / "batch_plan_command.txt").is_file() else "")
        norm_rows = [{**r, "inv_model": str(r.get("inv_model") or DEFAULT_AGY_INV_MODEL), "run_model": str(r.get("run_model") or DEFAULT_AGY_RUN_MODEL), "batch_path": str(r.get("batch_path") or default_bp), "launch_command": str(r.get("launch_command") or default_cmd)} for r in rows]
        pq.write_table(pa.Table.from_pylist(norm_rows, schema=BATCH_STATE_SCHEMA), tmp_path, compression="ZSTD"); os.replace(tmp_path, state_path); return state_path
    def plan_batch(self, ids_str: str, lot_override: Optional[int] = None, model: Optional[str] = None, runs_str: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, bg: bool = True, auto_start: bool = True, spawn_depth: int = 0, fail_fast_lot: bool = True, parent_batch_id: str = "", lot_minor_override: Optional[int] = None, parent_report_rel: str = "", parent_seq: str = "", head: bool = False, after: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None) -> Path:
        if head and bool(after and after.strip()): raise ValueError("[TOOL-DEVEX-07] Fail-Fast: --head and --after are mutually exclusive.")
        eff_to, eff_ito = (AgySettingsMixin.resolve_batch_timeout("max", override=timeout) if timeout is not None else None), (AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout) if idle_timeout is not None else None)
        c_inv_m, c_inv_e, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        queue, target_runs, version = self.resolve_mission_queue(ids_str), self.resolve_target_runs(runs_str), self.get_latest_version().lstrip("v")
        om_linter = OmManagerTool(root_dir=self.root_dir)
        for _, _, _, src_path in queue:
            om_linter.lint_mission_file(src_path, preflight=True, spawn_depth=int(spawn_depth))
        mission_ids = ",".join(s for _, s, _, _ in queue)
        launch_cmd = self.build_batch_plan_command(mission_ids, c_inv_m, c_run_m, runs_str=runs_str, target_runs=target_runs, effort=effort, timeout=eff_to, idle_timeout=eff_ito)
        batches_dir = self.root_dir / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        spawned_pid: Optional[int] = None; worker_pid: Optional[int] = None
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                q_rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                after_bid = str(self.resolve_batch_targets(after, rows=q_rows)[-1]["batch_id"]) if (after and after.strip()) else ""
                worker_pid = self.get_active_worker_pid()
                if worker_pid is None: self._check_git_clean(); self._check_no_active_pid()
                if lot_minor_override is not None and int(lot_minor_override) < 0: raise ValueError(f"[TOOL-DEVEX-07] lot_minor_override must be non-negative, got {lot_minor_override}.")
                p_bid = str(parent_batch_id or "").strip(); p_parsed = self.parse_lot_from_name(p_bid) if p_bid else None
                parent_lot = (p_parsed[0] if p_parsed is not None else next((int(r["lot"]) for r in q_rows if str(r.get("batch_id") or "") == p_bid), 0)) if (int(spawn_depth) > 0 and p_bid) else 0
                if int(spawn_depth) > 0 and parent_lot > 0:
                    lot_num = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows) if lot_override is not None else parent_lot
                    lot_minor = int(lot_minor_override) if lot_minor_override is not None else (self.detect_next_lot_minor(lot_num, q_rows=q_rows) if lot_num == parent_lot else 0)
                else: lot_num, lot_minor = self.detect_next_lot_number(lot_override=lot_override, q_rows=q_rows), (int(lot_minor_override) if lot_minor_override is not None else 0)
                now_dt = now_brussels(); now_iso, batch_id = now_dt.strftime("%Y-%m-%d %H:%M:%S"), f"ISO_{now_dt.strftime('%Y%m%d_%H%M%S')}_lot{lot_num}.{lot_minor}"
                batch_dir, batch_path = batches_dir / batch_id, f"data/batches/{batch_id}"
                new_row: Dict[str, Any] = {"batch_id": batch_id, "lot": lot_num, "status": "QUEUED", "missions_count": len(queue), "mission_ids": mission_ids, "inv_model": c_inv_m, "run_model": c_run_m, "queued_at": now_iso, "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": batch_path, "launch_command": launch_cmd, "spawn_depth": int(spawn_depth), "fail_fast_lot": bool(fail_fast_lot), "parent_batch_id": str(parent_batch_id or ""), "lot_minor": lot_minor, "parent_lot": parent_lot, "queue_rank": 0.0, "commit_sha": "", "build_id": ""}
                ordered_q = self.order_queue_rows(q_rows, insert_row=new_row, head=head, after_batch_id=after_bid or None)
                q_rank_idx = next(i for i, r in enumerate(ordered_q, start=1) if str(r["batch_id"]) == batch_id); build_id = f"b{q_rank_idx}-lot{lot_num}.{lot_minor}"; ordered_q[q_rank_idx - 1]["build_id"] = build_id
                batch_dir.mkdir(parents=True, exist_ok=True); tmp_cmd = batch_dir / f"batch_plan_command.txt.tmp.{os.getpid()}"
                tmp_cmd.write_text(launch_cmd + "\n", encoding="utf-8"); os.replace(tmp_cmd, batch_dir / "batch_plan_command.txt")
                plan_missions: List[Dict[str, Any]] = []; state_rows: List[Dict[str, Any]] = []
                for seq, src_id, slug, src_path in queue:
                    step_name, step_dir = f"{seq}__{src_id}_{slug}", batch_dir / f"{seq}__{src_id}_{slug}"; step_dir.mkdir(parents=True, exist_ok=True)
                    hydrated = self.hydrate_draft_target_runs(src_path.read_text(encoding="utf-8"), target_runs); (step_dir / "draft.md").write_text(hydrated, encoding="utf-8")
                    draft_sha = hashlib.sha256(hydrated.encode("utf-8")).hexdigest()
                    m_mode = next((mn for rx, mn in ((_MODE_WRITE_RE, "WRITE_COMMIT"), (_MODE_RO_PLAN_RE, "READ_ONLY_PLAN"), (_MODE_RO_PURE_RE, "READ_ONLY")) if rx.search(hydrated)), "WRITE_COMMIT")
                    m_sfx, p_root = _MODE_PROMPT_SUFFIX[m_mode], self.root_dir / "docs/prompts"
                    inv_src = (p_root / f"inv_{m_sfx}.txt") if (p_root / f"inv_{m_sfx}.txt").is_file() else (p_root / "inv.txt")
                    run_src = (p_root / f"run_{m_sfx}.txt") if (p_root / f"run_{m_sfx}.txt").is_file() else (p_root / "run.txt")
                    for src_f, dst_n in ((inv_src, "inv.txt"), (run_src, "run.txt"), (self.root_dir / "meta_prompt.yaml", "meta_prompt.yaml")): shutil.copy2(src_f, step_dir / dst_n)
                    AgyPromptContractMixin.prepare_isolated_prompt_initio(self.resolve_ssot_dir() / "prompt_initio.txt", step_dir / "prompt_initio.txt")
                    for log_n in STEP_LOG_FILES: (step_dir / log_n).write_text("", encoding="utf-8")
                    plan_missions.append({"seq": seq, "source_id": src_id, "slug": slug, "om_type": f"om-{m_sfx}", "step_dir": step_name, "source_file": f"docs/missions/{src_path.name}", "prompt_file": f"{batch_path}/{step_name}/prompt_initio.txt", "report_file": f"{batch_path}/{step_name}/final_report.md", "draft_sha256": draft_sha})
                    state_rows.append({"seq": seq, "source_id": src_id, "slug": slug, "status": "PENDING", "inv_model": c_inv_m, "run_model": c_run_m, "started_at": "", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": batch_path, "launch_command": launch_cmd})
                plan_payload = {"batch_id": batch_id, "build_id": build_id, "version": version, "lot": lot_num, "lot_minor": lot_minor, "om_type": (",".join(dict.fromkeys(str(m["om_type"]) for m in plan_missions)) or "om-write"), "batch_path": batch_path, "launch_command": launch_cmd, "model": c_inv_m, "inv_model": c_inv_m, "run_model": c_run_m, "effort": c_inv_e, "explicit_effort": (effort.strip().lower() if (effort and effort.strip()) else None), "inv_effort": c_inv_e, "run_effort": c_run_e, "timeout": eff_to, "idle_timeout": eff_ito, "created_at": now_iso, "spawn_depth": int(spawn_depth), "fail_fast_lot": bool(fail_fast_lot), "parent_batch_id": str(parent_batch_id or ""), "parent_lot": parent_lot, "parent_report": str(parent_report_rel or ""), "parent_seq": str(parent_seq or ""), "target_runs": target_runs, "missions": plan_missions}
                (batch_dir / "batch_plan.yaml").write_text(yaml.safe_dump(plan_payload, sort_keys=False, allow_unicode=True), encoding="utf-8"); (batch_dir / "batch_master.log").write_text("", encoding="utf-8")
                self.write_state_parquet_atomic(batch_dir, state_rows); self.render_run_batch_script(batch_dir, version, queue, model=model, effort=effort, inv_model=c_inv_m, run_model=c_run_m, timeout=eff_to, idle_timeout=eff_ito)
                self.write_lot_context_md(batch_dir, plan_payload, parent_report_rel=str(parent_report_rel or "")); self.write_queue_parquet_atomic(ordered_q)
                if auto_start and worker_pid is None and bg: spawned_pid = self.spawn_detached_worker()
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        mode_msg = f"started worker PID={spawned_pid}" if spawned_pid is not None else (f"queued behind active worker PID={worker_pid}" if worker_pid is not None else ("foreground run" if auto_start and not bg else "queued only"))
        print(f"📦 [BATCH PLANNED] {batch_id} ({len(queue)} mission(s), inv_model={c_inv_m}, run_model={c_run_m}, runs={len(target_runs)}, {mode_msg}) -> {batch_dir.as_posix()}")
        if auto_start and worker_pid is None and not bg: self.run_worker_loop()
        return batch_dir
    def update_step_state(self, batch_dir: Path, seq: str, status: str, exit_code: Optional[int] = None, commit_sha: Optional[str] = None) -> Path:
        state_path = batch_dir / "batch_state.parquet"
        if not state_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-04] batch_state.parquet not found in {batch_dir.as_posix()}")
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
        if not matched: raise ValueError(f"[TOOL-DEVEX-04] Sequence '{seq}' not found in {state_path.as_posix()}")
        self.write_state_parquet_atomic(batch_dir, rows)
        t_rows: List[Tuple[str, ...]] = [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), self.resolve_om_type(batch_dir, step_row=r), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["commit_sha"]), str(r["exit_code"])) for r in rows]
        print(format_ascii_table(("SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "COMMIT", "EXIT"), t_rows)); return state_path
    def resume_batch(self, batch_id: Optional[str] = None, reinv: bool = False, bg: bool = True, model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None) -> int:
        eff_to, eff_ito = (AgySettingsMixin.resolve_batch_timeout("max", override=timeout) if timeout is not None else None), (AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout) if idle_timeout is not None else None)
        if (active_pid := self.get_active_worker_pid()) is not None: raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Active batch worker already running (PID={active_pid}).")
        self._check_no_active_pid(); rows = self.read_queue_rows(ensure_exists=True); target: Optional[Dict[str, Any]] = None
        if batch_id and batch_id.strip():
            try: targets = self.resolve_batch_targets(batch_id, rows=rows)
            except ValueError as exc:
                if "matched 0" in str(exc): raise FileNotFoundError(f"[TOOL-DEVEX-07] Batch '{batch_id}' not found in batch_queue.parquet.") from exc
                raise ValueError(str(exc) if "[TOOL-DEVEX-07]" in str(exc) else f"[TOOL-DEVEX-07] {exc}") from exc
            target = targets[0] if len(targets) == 1 else next((r for r in targets if r["status"] not in ("DONE", "CANCELLED", "ARCHIVED")), targets[0])
        else:
            resumable = [r for r in rows if r["status"] in ("FAILED", "ABORTED")]
            target = resumable[-1] if resumable else next((r for r in rows if r["status"] == "QUEUED"), None)
            if target is None: raise RuntimeError("[TOOL-DEVEX-07] Fail-Fast: No FAILED, ABORTED or QUEUED batch found to resume.")
        if target["status"] in ("DONE", "CANCELLED", "ARCHIVED"): raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot resume batch '{target['batch_id']}' with terminal status '{target['status']}'.")
        target_id = str(target["batch_id"]); batch_dir = self.root_dir / "data/batches" / target_id; state_path = batch_dir / "batch_state.parquet"
        if not batch_dir.is_dir() or not (batch_dir / "run_batch.sh").is_file() or not state_path.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-07] Invalid or incomplete batch directory: {batch_dir.as_posix()}")
        if any(bool(v and v.strip()) for v in (model, inv_model, run_model, effort)):
            c_im, _, c_rm, _ = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort); s_rows = pq.read_table(state_path).to_pylist()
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
    raw_argv, parser = (list(sys.argv[1:]) if argv is None else list(argv)), argparse.ArgumentParser(description="[TOOL-DEVEX-04] [TOOL-DEVEX-07] Unified AGY Batch Auto-Queue Scheduler & Controller.")
    parser.add_argument("--archive-lots", default=None, type=str); parser.add_argument("--dry-run", action="store_true"); sub = parser.add_subparsers(dest="cmd", required=False)
    p_plan = sub.add_parser("plan"); p_plan.add_argument("--ids", required=True, type=str); p_plan.add_argument("--lot", default=None, type=int); p_plan.add_argument("--runs", default=None, type=str); p_plan.add_argument("--no-start", action="store_true"); p_plan.add_argument("--head", action="store_true"); p_plan.add_argument("--after", default=None, type=str)
    p_res = sub.add_parser("resume"); p_res.add_argument("--id", "--lot", dest="id", default=None, type=str); p_res.add_argument("--reinv", action="store_true"); p_wrk = sub.add_parser("worker"); p_wrk.add_argument("--start-id", default=None, type=str); p_wrk.add_argument("--resume", action="store_true"); p_wrk.add_argument("--reinv", action="store_true")
    for sp in (p_plan, p_res, p_wrk): sp.add_argument("--model", default=None, type=str); sp.add_argument("--inv-model", default=None, type=str); sp.add_argument("--run-model", default=None, type=str); sp.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str); sp.add_argument("--timeout", default=None, type=float); sp.add_argument("--idle-timeout", default=None, type=float)
    for sp in (p_plan, p_res): sp.add_argument("--bg", dest="bg", action="store_true", default=True); sp.add_argument("--fg", dest="bg", action="store_false")
    p_can = sub.add_parser("cancel"); p_can.add_argument("--id", "--lot", dest="id", required=True, type=str); p_stop = sub.add_parser("stop"); p_stop.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_bu = sub.add_parser("update"); p_bu.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_bu.add_argument("--status", required=True, type=str)
    p_bd = sub.add_parser("delete"); p_bd.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_arc = sub.add_parser("archive"); p_arc.add_argument("--lot", "--id", dest="lot", required=True, type=str); p_arc.add_argument("--dry-run", action="store_true"); p_st = sub.add_parser("status"); p_st.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_rl = sub.add_parser("resolve-log"); p_rl.add_argument("--id", "--lot", dest="id", default=None, type=str)
    p_fc = sub.add_parser("format-commit"); p_fc.add_argument("--batch-dir", required=True, type=str); p_fc.add_argument("--slug", required=True, type=str); p_fc.add_argument("--type", dest="commit_type", default=None, type=str); p_fc.add_argument("--scope", default=None, type=str); p_exp = sub.add_parser("export-reports"); p_exp.add_argument("--lot", "--id", dest="lot", default=None, type=str); p_exp.add_argument("--output", default=None, type=str)
    p_upd = sub.add_parser("update-state"); p_upd.add_argument("--batch-dir", required=True, type=str); p_upd.add_argument("--seq", required=True, type=str); p_upd.add_argument("--status", required=True, choices=("PENDING", "RUNNING_INV", "RUNNING_RUN", "DONE", "FAILED", "ABORTED")); p_upd.add_argument("--exit-code", default=None, type=int); p_upd.add_argument("--commit-sha", default=None, type=str)
    p_heal = sub.add_parser("heal"); p_heal.add_argument("--batch-dir", required=True, type=str); p_heal.add_argument("--seq", required=True, type=str); p_heal.add_argument("--slug", required=True, type=str); p_heal.add_argument("--phase", required=True, choices=("run", "qa", "spawn", "om_lint")); p_heal.add_argument("--mode", required=True, choices=("WRITE_COMMIT", "READ_ONLY_PLAN", "READ_ONLY")); p_heal.add_argument("--exit-code", required=True, type=int); p_heal.add_argument("--stderr", default="", type=str); p_heal.add_argument("--run-model", default=None, type=str); p_heal.add_argument("--effort", default=None, choices=list(VALID_EFFORT_LEVELS), type=str); p_heal.add_argument("--max-attempts", default=None, type=int); p_heal.add_argument("--timeout", default=None, type=float)
    p_cln = sub.add_parser("agy-clean"); p_cln.add_argument("--keep-recent", default=DEFAULT_CONVERSATIONS_KEEP_RECENT, type=int); p_cln.add_argument("--compact", action="store_true"); p_cln.add_argument("--dry-run", action="store_true")
    args, tool = parser.parse_args(raw_argv), BatchSchedulerTool()
    if args.archive_lots or args.cmd == "archive": tool.archive_batches(args.archive_lots or args.lot, dry_run=args.dry_run); return 0
    if not args.cmd: parser.error("the following arguments are required: cmd or --archive-lots")
    if args.cmd == "plan": tool.plan_batch(args.ids, lot_override=args.lot, model=args.model, runs_str=args.runs, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, bg=args.bg, auto_start=not args.no_start, head=args.head, after=args.after, timeout=args.timeout, idle_timeout=args.idle_timeout); return 0
    if args.cmd == "resume": return tool.resume_batch(batch_id=args.id, reinv=args.reinv, bg=args.bg, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout)
    if args.cmd == "worker": return tool.run_worker_loop(start_batch_id=args.start_id, resume=args.resume, reinv=args.reinv, model=args.model, effort=args.effort, inv_model=args.inv_model, run_model=args.run_model, timeout=args.timeout, idle_timeout=args.idle_timeout)
    if args.cmd == "cancel": c = tool.cancel_batch(args.id); print(f"🗑️ [BATCH CANCELLED] {c['batch_id']} (lot{c['lot']}.{int(c.get('lot_minor') or 0)})" if "batch_id" in c else f"🗑️ [BATCHES CANCELLED] {c['count']} lot(s): {', '.join(c['batch_ids'])}"); return 0
    if args.cmd == "update": tool.update_batch_status(args.lot, args.status); return 0
    if args.cmd == "delete": tool.delete_batch(args.lot); return 0
    if args.cmd == "stop": pid = tool.stop_active_batch(lot_query=args.lot); print(f"🛑 [BATCH STOPPED] Terminated active worker PID={pid}" if pid is not None else (f"⚪ [BATCH STOPPED] Reconciled target '{args.lot}' without interrupting unrelated worker." if args.lot else "⚪ [BATCH STOPPED] No active worker PID; reconciled stale RUNNING states.")); return 0
    if args.cmd == "status": print(tool.render_batch_status(lot_query=args.lot)); return 0
    if args.cmd == "resolve-log": log_p, root_r = tool.resolve_batch_log_path(args.id).resolve(), tool.root_dir.resolve(); print(log_p.as_posix() if os.environ.get("GEO_ETL_BATCH_ROOT", "").strip() else (log_p.relative_to(root_r).as_posix() if log_p.is_relative_to(root_r) else log_p.as_posix())); return 0
    if args.cmd == "export-reports": res = tool.export_batch_reports(lot_query=args.lot, output_path=args.output); print(f"📦 [BATCH REPORTS EXPORTED] lots={res['lots_count']} | reports={res['reports_found']}/{res['missions_total']} (missing={res['reports_missing']}) -> {res['output_path']}"); return 0
    if args.cmd == "format-commit": print(tool.format_lot_commit_message(Path(args.batch_dir), args.slug, commit_type=args.commit_type, scope=args.scope)); return 0
    if args.cmd == "heal": return tool.run_self_heal_recovery(Path(args.batch_dir), args.seq, args.slug, args.phase, args.mode, args.exit_code, stderr_text=args.stderr, run_model=args.run_model, effort=args.effort, max_attempts=args.max_attempts, heal_timeout=args.timeout)
    if args.cmd == "agy-clean": r = tool.run_conversations_hygiene(keep_recent=args.keep_recent, compact=args.compact, dry_run=args.dry_run); detail = (f"{r['message']} | cmds={'; '.join(' '.join(c) for c in r['commands'])}" if r["dry_run"] else (f"{r['message']} | stdout={r['stdout']}" if r["stdout"] else str(r["message"]))); print(f"🧹 [AGY-CLEAN] status={r['status']} | keep_recent={r['keep_recent']} | compact={r['compact']} | dry_run={r['dry_run']} | {detail}"); return 0
    tool.update_step_state(Path(args.batch_dir), args.seq, args.status, exit_code=args.exit_code, commit_sha=args.commit_sha); return 0

__all__ = ["BATCH_QUEUE_SCHEMA", "BATCH_STATE_SCHEMA", "VALID_QUEUE_STATUSES", "BatchSchedulerTool", "DEFAULT_AGY_INV_MODEL", "DEFAULT_AGY_MODEL", "DEFAULT_AGY_RUN_MODEL", "STEP_LOG_FILES", "main"]
if __name__ == "__main__": sys.exit(main())
