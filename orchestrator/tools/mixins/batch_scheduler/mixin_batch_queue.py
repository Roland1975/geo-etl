# tools/mixins/batch_scheduler/mixin_batch_queue.py
"""[ORCH-BATCH-01] Atomic ZSTD Parquet batch queue registry and Option-1/legacy lot bootstrap mixin."""

from datetime import datetime
import fcntl, os, re
from typing import Any, Dict, List, Optional
import pyarrow as pa, pyarrow.parquet as pq, yaml

from tools.base_tool import format_build_id, parse_build_seq, parse_lot_from_name
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL
from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin

VALID_QUEUE_STATUSES = ("QUEUED", "RUNNING", "DONE", "FAILED", "CANCELLED", "ABORTED", "ARCHIVED")
BATCH_QUEUE_SCHEMA = pa.schema([
    ("batch_id", pa.string()), ("lot", pa.int32()), ("status", pa.string()), ("missions_count", pa.int32()),
    ("mission_ids", pa.string()), ("inv_model", pa.string()), ("run_model", pa.string()),
    ("queued_at", pa.string()), ("started_at", pa.string()), ("ended_at", pa.string()),
    ("duration_s", pa.float64()), ("pid", pa.int32()), ("exit_code", pa.int32()), ("error_reason", pa.string()),
    ("batch_path", pa.string()), ("launch_command", pa.string()),
    ("spawn_depth", pa.int32()), ("fail_fast_lot", pa.bool_()), ("parent_batch_id", pa.string()), ("lot_minor", pa.int32()),
    ("parent_lot", pa.int32()), ("queue_rank", pa.float64()), ("commit_sha", pa.string()), ("build_id", pa.string()),
    ("enqueued_paths", pa.string()), ("enqueued_sha256", pa.string()), ("materialized", pa.bool_()),
    ("parent_report", pa.string()), ("parent_seq", pa.string()),
])
_OPTION1_TS_RE = re.compile(r"^b\d{1,5}-lot\d+(?:\.\d+)?__[a-z0-9_-]+__(\d{4})(\d{2})(\d{2})[_T](\d{2})(\d{2})(\d{2})$")
_DEQUEUE_ERR_CODE_RE = re.compile(r"(?:\*\*)?error_code(?:\*\*)?\s*:\s*`?([a-z0-9_]+)`?", re.IGNORECASE)


class BatchQueueMixin:
    """[ORCH-BATCH-01] Orthogonal mixin managing data/batches/batch_queue.parquet with flock atomicity."""

    def bootstrap_queue_from_batches(self: Any) -> List[Dict[str, Any]]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"
        if not batches_dir.is_dir(): return []
        catalog = BatchTargetScopeMixin.load_workspace_targets(batches_root, orchestrator_root=getattr(self, "orchestrator_root", None))
        prefixes = [str(p).strip() for p in catalog["batch_dir_prefixes"] if str(p).strip()]
        legacy_ts_re = re.compile(rf"^(?:{'|'.join(re.escape(p) for p in prefixes)})_(\d{{4}})(\d{{2}})(\d{{2}})_(\d{{2}})(\d{{2}})(\d{{2}})_")
        rows: List[Dict[str, Any]] = []
        scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
        batch_dirs = sorted({d for root in scan_roots for pat in ("b*-lot*", *(f"{p}_*_lot*" for p in prefixes)) for d in root.glob(pat) if d.is_dir()})
        for bdir in batch_dirs:
            if (parsed_lot := parse_lot_from_name(bdir.name)) is None: continue
            lot_num, lot_minor, is_archived = parsed_lot[0], parsed_lot[1], bdir.parent.name in ("_archive", "archived")
            plan_p, state_p, pid_p = bdir / "batch_plan.yaml", bdir / "batch_state.parquet", bdir / "batch.pid"
            plan: Dict[str, Any] = {}
            if plan_p.is_file() and isinstance((loaded := yaml.safe_load(plan_p.read_text(encoding="utf-8"))), dict): plan = loaded
            s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist() if state_p.is_file() else []
            raw_missions = plan.get("missions")
            plan_missions: List[Any] = raw_missions if isinstance(raw_missions, list) else []
            m_ids = [str(r.get("source_id", "")) for r in s_rows if r.get("source_id")] or [str(m.get("source_id", "")) for m in plan_missions if isinstance(m, dict) and m.get("source_id")]
            missions_count = len(s_rows) if s_rows else len(plan_missions)
            inv_m = str(plan.get("inv_model") or plan.get("model") or (s_rows[0].get("inv_model") if s_rows else "") or DEFAULT_AGY_INV_MODEL)
            run_m = str(plan.get("run_model") or plan.get("model") or (s_rows[0].get("run_model") if s_rows else "") or DEFAULT_AGY_RUN_MODEL)
            queued_at = str(plan.get("created_at") or "")
            if not queued_at and (m_ts := legacy_ts_re.match(bdir.name) or _OPTION1_TS_RE.match(bdir.name)):
                queued_at = f"{m_ts.group(1)}-{m_ts.group(2)}-{m_ts.group(3)} {m_ts.group(4)}:{m_ts.group(5)}:{m_ts.group(6)}"
            pid_val, pid_alive = 0, False
            if not is_archived and pid_p.is_file() and (raw_pid := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                cand_pid = int(raw_pid)
                try: os.kill(cand_pid, 0); pid_val, pid_alive = cand_pid, True
                except OSError: pid_val, pid_alive = 0, False
            starts = [str(r.get("started_at", "")) for r in s_rows if r.get("started_at")]
            ends = [str(r.get("ended_at", "")) for r in s_rows if r.get("ended_at")]
            started_at, ended_at = (min(starts) if starts else ""), (max(ends) if ends else "")
            statuses = [str(r.get("status", "PENDING")) for r in s_rows]
            status, exit_code, err_reason, is_mat = "DONE", 0, "", True
            if is_archived: status, exit_code, err_reason = "ARCHIVED", 0, ""
            elif pid_alive: status, ended_at, exit_code, err_reason = "RUNNING", "", 0, ""
            elif not statuses and (dq_p := bdir / "dequeue_error.md").is_file():
                m_ec = _DEQUEUE_ERR_CODE_RE.search(dq_p.read_text(encoding="utf-8", errors="replace"))
                status, exit_code, err_reason, is_mat = "FAILED", 1, (m_ec.group(1) if m_ec else "dequeue_failed"), (bdir / "run_batch.sh").is_file()
            elif not statuses: status = "QUEUED" if (bdir / "run_batch.sh").is_file() else "DONE"
            elif all(s == "DONE" for s in statuses): status, exit_code, err_reason = "DONE", 0, ""
            elif any(s == "FAILED" for s in statuses):
                fail_rc = next((int(r.get("exit_code") or 1) for r in s_rows if r.get("status") == "FAILED"), 1)
                status, exit_code, err_reason = "FAILED", fail_rc, "batch_script_failed"
            elif any(s.startswith("RUNNING") for s in statuses): status, exit_code, err_reason = "ABORTED", 130, "interrupted_stale_pid"
            elif all(s == "PENDING" for s in statuses): status, exit_code, err_reason = "QUEUED", 0, ""
            else: status, exit_code, err_reason = "ABORTED", 130, "interrupted_stale_pid"
            duration_s = round(sum(float(r.get("duration_s") or 0.0) for r in s_rows), 2)
            if started_at and ended_at:
                try:
                    dt_s, dt_e = datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S"), datetime.strptime(ended_at, "%Y-%m-%d %H:%M:%S")
                    duration_s = round(max(0.0, (dt_e - dt_s).total_seconds()), 2)
                except ValueError: pass
            cmd_p = bdir / "batch_plan_command.txt"
            launch_cmd = cmd_p.read_text(encoding="utf-8", errors="replace").strip() if cmd_p.is_file() else ""
            if not launch_cmd and m_ids:
                raw_tr = plan.get("target_runs")
                launch_cmd = self.build_batch_plan_command(",".join(m_ids), inv_m, run_m, target_runs=[r for r in raw_tr if isinstance(r, dict)] if isinstance(raw_tr, list) else None, target=str(plan.get("target") or "").strip() or None, om_targets=plan.get("om_targets"))
            batch_path = f"data/batches/{bdir.parent.name}/{bdir.name}" if is_archived else f"data/batches/{bdir.name}"
            p_bid = str(plan.get("parent_batch_id") or "")
            p_parsed = parse_lot_from_name(p_bid)
            lot_min_val = int(plan["lot_minor"]) if plan.get("lot_minor") is not None else lot_minor
            parent_lot = int(plan["parent_lot"]) if plan.get("parent_lot") is not None else (p_parsed[0] if p_parsed else 0)
            c_shas = [str(r.get("commit_sha") or "").strip() for r in s_rows if str(r.get("commit_sha") or "").strip()]
            commit_sha, build_id = (c_shas[-1] if c_shas else str(plan.get("commit_sha") or "").strip()), str(plan.get("build_id") or "").strip()
            enq_paths = ",".join(str(m.get("source_file") or "") for m in plan_missions if isinstance(m, dict) and m.get("source_file"))
            enq_shas = ",".join(str(m.get("draft_sha256") or "") for m in plan_missions if isinstance(m, dict) and m.get("draft_sha256"))
            rows.append({
                "batch_id": bdir.name, "lot": lot_num, "status": status, "missions_count": missions_count, "mission_ids": ",".join(m_ids),
                "inv_model": inv_m, "run_model": run_m, "queued_at": queued_at, "started_at": started_at, "ended_at": ended_at,
                "duration_s": duration_s, "pid": pid_val, "exit_code": exit_code, "error_reason": err_reason, "batch_path": batch_path,
                "launch_command": launch_cmd, "spawn_depth": int(plan.get("spawn_depth") or 0),
                "fail_fast_lot": bool(True if plan.get("fail_fast_lot") is None else plan.get("fail_fast_lot")),
                "parent_batch_id": p_bid, "lot_minor": lot_min_val, "parent_lot": parent_lot, "queue_rank": 0.0,
                "commit_sha": commit_sha, "build_id": build_id, "enqueued_paths": enq_paths, "enqueued_sha256": enq_shas,
                "materialized": is_mat, "parent_report": str(plan.get("parent_report") or ""), "parent_seq": str(plan.get("parent_seq") or ""),
            })
        ordered = self.order_queue_rows(rows)
        for idx, r in enumerate(ordered, start=1):
            if not r["build_id"]: seq = parse_build_seq(str(r.get("batch_id") or "")); r["build_id"] = format_build_id(seq if seq is not None else idx, int(r["lot"]), int(r["lot_minor"]))
        return ordered

    def write_queue_parquet_atomic(self: Any, rows: List[Dict[str, Any]]) -> Any:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        norm_rows: List[Dict[str, Any]] = []
        for r in rows:
            st, bid = str(r["status"]), str(r["batch_id"])
            if st not in VALID_QUEUE_STATUSES: raise ValueError(f"[ORCH-BATCH-01] Invalid batch queue status '{st}' for batch '{bid}'.")
            default_bp, p_bid = (f"data/batches/_archive/{bid}" if st == "ARCHIVED" else f"data/batches/{bid}"), str(r.get("parent_batch_id") or "")
            p_cur, p_par = parse_lot_from_name(bid), parse_lot_from_name(p_bid)
            norm_rows.append({
                "batch_id": bid, "lot": int(r["lot"]), "status": st, "missions_count": int(r["missions_count"]), "mission_ids": str(r["mission_ids"]),
                "inv_model": str(r["inv_model"]), "run_model": str(r["run_model"]), "queued_at": str(r["queued_at"]),
                "started_at": str(r["started_at"]), "ended_at": str(r["ended_at"]), "duration_s": float(r["duration_s"]),
                "pid": int(r["pid"]), "exit_code": int(r["exit_code"]), "error_reason": str(r["error_reason"]),
                "batch_path": str(r.get("batch_path") or default_bp), "launch_command": str(r.get("launch_command") or ""),
                "spawn_depth": int(r.get("spawn_depth") or 0), "fail_fast_lot": bool(True if r.get("fail_fast_lot") is None else r.get("fail_fast_lot")),
                "parent_batch_id": p_bid,
                "lot_minor": int(r["lot_minor"]) if r.get("lot_minor") is not None else (p_cur[1] if p_cur else 0),
                "parent_lot": int(r["parent_lot"]) if r.get("parent_lot") is not None else (p_par[0] if p_par else 0),
                "queue_rank": float(r["queue_rank"]) if r.get("queue_rank") is not None else 0.0,
                "commit_sha": str(r.get("commit_sha") or ""), "build_id": str(r.get("build_id") or ""),
                "enqueued_paths": str(r.get("enqueued_paths") or ""), "enqueued_sha256": str(r.get("enqueued_sha256") or ""),
                "materialized": bool(True if r.get("materialized") is None else r.get("materialized")),
                "parent_report": str(r.get("parent_report") or ""), "parent_seq": str(r.get("parent_seq") or ""),
            })
        norm_rows = self.order_queue_rows(norm_rows)
        for idx, r in enumerate(norm_rows, start=1):
            if not r["build_id"]: seq = parse_build_seq(str(r.get("batch_id") or "")); r["build_id"] = format_build_id(seq if seq is not None else idx, int(r["lot"]), int(r["lot_minor"]))
        rows[:] = norm_rows; q_path = batches_dir / "batch_queue.parquet"
        tmp_path = batches_dir / f"batch_queue.parquet.tmp.{os.getpid()}"
        pq.write_table(pa.Table.from_pylist(norm_rows, schema=BATCH_QUEUE_SCHEMA), tmp_path, compression="ZSTD")
        os.replace(tmp_path, q_path)
        return q_path

    def read_queue_rows(self: Any, ensure_exists: bool = True) -> List[Dict[str, Any]]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                if q_path.is_file():
                    rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
                    for idx, r in enumerate(rows):
                        bid, st, p_bid = str(r["batch_id"]), str(r.get("status") or ""), str(r.get("parent_batch_id") or "")
                        p_cur, p_par = parse_lot_from_name(bid), parse_lot_from_name(p_bid)
                        r["batch_path"], r["launch_command"] = str(r.get("batch_path") or (f"data/batches/_archive/{bid}" if st == "ARCHIVED" else f"data/batches/{bid}")), str(r.get("launch_command") or "")
                        r["spawn_depth"], r["fail_fast_lot"], r["parent_batch_id"] = int(r.get("spawn_depth") or 0), bool(True if r.get("fail_fast_lot") is None else r.get("fail_fast_lot")), p_bid
                        r["lot_minor"] = int(r["lot_minor"]) if r.get("lot_minor") is not None else (p_cur[1] if p_cur else 0)
                        r["parent_lot"] = int(r["parent_lot"]) if r.get("parent_lot") is not None else (p_par[0] if p_par else 0)
                        raw_rk = r.get("queue_rank"); r["queue_rank"] = float(raw_rk) if (raw_rk is not None and float(raw_rk) > 0.0) else float((idx + 1) * 100)
                        r["commit_sha"], r["build_id"] = str(r.get("commit_sha") or ""), str(r.get("build_id") or "")
                        r["enqueued_paths"], r["enqueued_sha256"], r["materialized"] = str(r.get("enqueued_paths") or ""), str(r.get("enqueued_sha256") or ""), bool(True if r.get("materialized") is None else r.get("materialized"))
                        r["parent_report"], r["parent_seq"] = str(r.get("parent_report") or ""), str(r.get("parent_seq") or "")
                    rows.sort(key=lambda r: (float(r["queue_rank"]), int(r["lot"]), int(r["lot_minor"]), str(r.get("queued_at") or ""), str(r["batch_id"])))
                    for idx, r in enumerate(rows, start=1):
                        if not r["build_id"]: seq = parse_build_seq(str(r.get("batch_id") or "")); r["build_id"] = format_build_id(seq if seq is not None else idx, int(r["lot"]), int(r["lot_minor"]))
                    return rows
                rows = self.bootstrap_queue_from_batches()
                if ensure_exists: self.write_queue_parquet_atomic(rows)
                return rows
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def mutate_queue_row(self: Any, batch_id: str, updates: Optional[Dict[str, Any]] = None, append_row: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                if append_row is not None:
                    st = str(append_row["status"])
                    if st not in VALID_QUEUE_STATUSES: raise ValueError(f"[ORCH-BATCH-01] Invalid batch queue status '{st}'.")
                    rows = [r for r in rows if r["batch_id"] != batch_id]; rows.append(dict(append_row))
                if updates is not None:
                    if "status" in updates and str(updates["status"]) not in VALID_QUEUE_STATUSES:
                        raise ValueError(f"[ORCH-BATCH-01] Invalid batch queue status '{updates['status']}'.")
                    target = next((r for r in rows if r["batch_id"] == batch_id), None)
                    if target is None: raise FileNotFoundError(f"[ORCH-BATCH-01] Batch '{batch_id}' not found in batch_queue.parquet.")
                    target.update(updates)
                    if target.get("started_at") and target.get("ended_at") and "duration_s" not in updates:
                        try:
                            dt_s, dt_e = datetime.strptime(str(target["started_at"]), "%Y-%m-%d %H:%M:%S"), datetime.strptime(str(target["ended_at"]), "%Y-%m-%d %H:%M:%S")
                            target["duration_s"] = round(max(0.0, (dt_e - dt_s).total_seconds()), 2)
                        except ValueError: pass
                self.write_queue_parquet_atomic(rows)
                return rows
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
