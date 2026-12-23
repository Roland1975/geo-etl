# tools/mixins/batch_scheduler/mixin_batch_control.py
"""[ORCH-BATCH-01] Batch queue cancellation, active worker stop, multi-target status, and log resolver mixin."""

from datetime import datetime
import fcntl, os, re, shutil, signal, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq, yaml

from tools.base_tool import format_ascii_table, now_brussels
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

_LAUNCH_TARGET_RE = re.compile(r'\btarget="([^"]+)"')
_OPT1_TARGET_RE = re.compile(r"__([a-z0-9_-]+)__\d{8}[_T]\d{6}$")
_QUEUE_STATUS_HEADERS: Tuple[str, ...] = (
    "RANK", "LOT", "TARGET", "BATCH_ID", "TYPE", "STATUS", "MISSIONS",
    "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "EXIT",
)
_DETAIL_STATUS_HEADERS: Tuple[str, ...] = (
    "SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT",
    "DURATION_M", "PASSES", "EST_TOK", "KV%", "COMMIT", "EXIT",
)


class BatchControlMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing cancel_batch, stop_active_batch, render_batch_status, and resolve_batch_log_path."""

    def cancel_batch(self: Any, batch_ref: str) -> Dict[str, Any]:
        if not (raw := (batch_ref or "").strip()): raise ValueError("[ORCH-BATCH-01] Batch identifier is required for cancel_batch.")
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                try: targets = self.resolve_batch_targets(raw, rows=rows)
                except ValueError as exc:
                    if "matched 0" in str(exc): raise FileNotFoundError(f"[ORCH-BATCH-01] Batch '{batch_ref}' not found in batch_queue.parquet.") from exc
                    raise ValueError(str(exc) if "[ORCH-BATCH-01]" in str(exc) else f"[ORCH-BATCH-01] {exc}") from exc
                allowed_parents = {batches_dir.resolve(), (batches_dir / "_archive").resolve(), (batches_dir / "archived").resolve()}
                prepared: List[Tuple[Dict[str, Any], Path]] = []
                for target in targets:
                    if target["status"] == "RUNNING": raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Cannot cancel RUNNING batch '{target['batch_id']}'; use 'make batch-stop' to interrupt the active worker.")
                    if target["status"] != "QUEUED":
                        hint = f" Target a specific sub-lot (e.g. lot{int(target['lot'])}.<minor>)." if len(targets) > 1 else ""
                        raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Cannot cancel batch '{target['batch_id']}' with status '{target['status']}' (only QUEUED batches can be cancelled).{hint}")
                    if (target_dir := self.resolve_batch_dir(target)).exists() and target_dir.resolve().parent not in allowed_parents:
                        raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to delete directory outside data/batches: {target_dir.as_posix()}")
                    prepared.append((target, target_dir))
                t_ids, t_root_lots = {str(t["batch_id"]) for t in targets}, {int(t["lot"]) for t in targets if int(t.get("lot_minor") or 0) == 0}
                for r in rows:
                    if str(r["batch_id"]) not in t_ids and r["status"] == "QUEUED" and (str(r.get("parent_batch_id") or "") in t_ids or (int(r["lot"]) in t_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in t_root_lots):
                        if (c_dir := self.resolve_batch_dir(r)).exists() and c_dir.resolve().parent not in allowed_parents:
                            raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to delete directory outside data/batches: {c_dir.as_posix()}")
                        prepared.append((r, c_dir))
                now_iso, cancelled = now_brussels().strftime("%Y-%m-%d %H:%M:%S"), []
                for target, target_dir in prepared:
                    replay_cmd = self.format_batch_replay_command(target)
                    if target_dir.exists(): shutil.rmtree(target_dir)
                    target.update({"status": "CANCELLED", "ended_at": now_iso, "error_reason": "cancelled_by_user", "pid": 0, "exit_code": 0, "launch_command": replay_cmd})
                    print(f"🔁 [REPLAY COMMAND] {replay_cmd}"); cancelled.append({**dict(target), "replay_command": replay_cmd})
                self.write_queue_parquet_atomic(rows)
                return cancelled[0] if len(cancelled) == 1 else {"count": len(cancelled), "batch_ids": [c["batch_id"] for c in cancelled], "cancelled": cancelled, "replay_commands": [c["replay_command"] for c in cancelled]}
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def stop_active_batch(self: Any, lot_query: Optional[str] = None) -> Optional[int]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path, raw_q, stopped_pid = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet", (lot_query or "").strip(), None
        allowed_parents = {batches_dir.resolve(), (batches_dir / "_archive").resolve(), (batches_dir / "archived").resolve()}
        d_ids: Set[str] = set(); d_root_lots: Set[int] = set(); target_ids: Set[str] = set(); pre_running_ids: Set[str] = set(); pre_running_root_lots: Set[int] = set(); run_bdirs: List[Path] = []
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows, active_pid = (pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()), self.get_active_worker_pid()
                if raw_q:
                    direct = self.resolve_batch_targets(raw_q, rows=rows)
                    d_ids, d_root_lots = {str(t["batch_id"]) for t in direct}, {int(t["lot"]) for t in direct if int(t.get("lot_minor") or 0) == 0}
                    family = [r for r in rows if str(r["batch_id"]) in d_ids or str(r.get("parent_batch_id") or "") in d_ids or (int(r["lot"]) in d_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in d_root_lots]
                    target_ids, fam_running = {str(r["batch_id"]) for r in family}, [r for r in family if r["status"] == "RUNNING"]
                    run_bdirs = [self.resolve_batch_dir(r) for r in fam_running]
                    fam_owns = active_pid is not None and any(int(r.get("pid") or 0) == active_pid for r in fam_running)
                    other_owns = active_pid is not None and any(r["status"] == "RUNNING" and str(r["batch_id"]) not in target_ids and int(r.get("pid") or 0) == active_pid for r in rows)
                    should_kill_worker = active_pid is not None and bool(fam_running) and (fam_owns or not other_owns)
                else:
                    run_rows = [r for r in rows if r["status"] == "RUNNING"]
                    pre_running_ids, pre_running_root_lots, run_bdirs, should_kill_worker = {str(r["batch_id"]) for r in run_rows}, {int(r["lot"]) for r in run_rows if int(r.get("lot_minor") or 0) == 0}, [self.resolve_batch_dir(r) for r in run_rows], active_pid is not None
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        if should_kill_worker and active_pid is not None:
            self_pid, self_pgid = os.getpid(), os.getpgrp()
            root_pids: Set[int] = {active_pid} | {int(pt) for rb in run_bdirs if (pf := rb / "batch.pid").is_file() and (pt := pf.read_text(encoding="utf-8", errors="replace").strip()).isdigit() and int(pt) > 1}
            ch_map: Dict[int, List[int]] = {}; pg_map: Dict[int, int] = {}
            for pe in (Path("/proc").iterdir() if Path("/proc").is_dir() else ()):
                if not pe.name.isdigit(): continue
                try:
                    st = (pe / "stat").read_text(encoding="utf-8", errors="ignore")
                    if (rp := st.rfind(")")) > 0 and len(fl := st[rp + 2 :].split()) >= 3 and fl[0] != "Z":
                        pid_i = int(pe.name); ch_map.setdefault(int(fl[1]), []).append(pid_i); pg_map[pid_i] = int(fl[2])
                except (OSError, ValueError, IndexError): continue
            bfs: List[int] = list(root_pids); desc_pids: Set[int] = {p for p in root_pids if p != active_pid and p > 1 and p != self_pid}; desc_pgids: Set[int] = {pg for p in desc_pids if (pg := pg_map.get(p, 0)) > 1 and pg != self_pgid and pg != active_pid}
            while bfs:
                for ch in ch_map.get(bfs.pop(0), ()):
                    if ch not in desc_pids and ch > 1 and ch != self_pid:
                        desc_pids.add(ch); bfs.append(ch)
                        if (pg := pg_map.get(ch, 0)) > 1 and pg != self_pgid and pg != active_pid: desc_pgids.add(pg)
            for fn in (os.killpg, os.kill):
                try: fn(active_pid, signal.SIGTERM); break
                except OSError: continue
            deadline, alive, desc_termed, live_desc = time.monotonic() + 2.0, True, False, set(desc_pids)
            while time.monotonic() < deadline:
                if alive:
                    try:
                        if os.waitpid(active_pid, os.WNOHANG)[0] == active_pid: alive = False
                    except ChildProcessError: pass
                    if alive and (sp := Path(f"/proc/{active_pid}/stat")).is_file() and (rs := sp.read_text(encoding="utf-8", errors="replace"))[rs.rfind(")") + 2 : rs.rfind(")") + 3] == "Z": alive = False
                    if alive:
                        try: os.kill(active_pid, 0)
                        except OSError: alive = False
                still: Set[int] = set()
                for dp in live_desc:
                    if (sp := Path(f"/proc/{dp}/stat")).is_file() and (rs := sp.read_text(encoding="utf-8", errors="replace"))[rs.rfind(")") + 2 : rs.rfind(")") + 3] == "Z": continue
                    try: os.kill(dp, 0); still.add(dp)
                    except OSError: continue
                live_desc = still
                if not alive and live_desc and not desc_termed:
                    desc_termed = True
                    for fn, tids in ((os.killpg, desc_pgids), (os.kill, live_desc)):
                        for tid in tids:
                            try: fn(tid, signal.SIGTERM)
                            except OSError: pass
                if not alive and not live_desc: break
                time.sleep(0.05)
            for fn, tids in [pair for cond, pairs in ((alive, ((os.killpg, {active_pid}), (os.kill, {active_pid}))), (bool(live_desc), ((os.killpg, desc_pgids), (os.kill, live_desc)))) if cond for pair in pairs]:
                for tid in tids:
                    try: fn(tid, signal.SIGKILL)
                    except OSError: pass
            stopped_pid = active_pid; (batches_dir / "batch_active.pid").unlink(missing_ok=True)
        elif not raw_q: (batches_dir / "batch_active.pid").unlink(missing_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                now_iso, reason = now_brussels().strftime("%Y-%m-%d %H:%M:%S"), ("stopped_by_user" if stopped_pid is not None else "stale_pid_reconciled")
                scope = [r for r in rows if str(r["batch_id"]) in target_ids or str(r.get("parent_batch_id") or "") in d_ids or (int(r["lot"]) in d_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in d_root_lots] if raw_q else [r for r in rows if r["status"] == "RUNNING" or str(r["batch_id"]) in pre_running_ids or (r["status"] == "QUEUED" and (str(r.get("parent_batch_id") or "") in pre_running_ids or (int(r["lot"]) in pre_running_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in pre_running_root_lots))]
                for r in scope:
                    if r["status"] == "QUEUED" and (q_dir := self.resolve_batch_dir(r)).exists() and q_dir.resolve().parent not in allowed_parents:
                        raise RuntimeError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to delete directory outside data/batches: {q_dir.as_posix()}")
                for r in scope:
                    bdir = self.resolve_batch_dir(r)
                    if r["status"] == "RUNNING":
                        (bdir / "batch.pid").unlink(missing_ok=True); r.update({"status": "ABORTED", "ended_at": now_iso, "pid": 0, "exit_code": -15, "error_reason": reason})
                        if r.get("started_at"):
                            try: r["duration_s"] = round(max(0.0, (datetime.strptime(now_iso, "%Y-%m-%d %H:%M:%S") - datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S")).total_seconds()), 2)
                            except ValueError: pass
                        self.reconcile_aborted_batch_state(bdir, ended_at=now_iso, exit_code=-15)
                    elif r["status"] == "ABORTED": (bdir / "batch.pid").unlink(missing_ok=True); self.reconcile_aborted_batch_state(bdir, ended_at=str(r.get("ended_at") or "").strip() or now_iso, exit_code=-15)
                    elif r["status"] == "QUEUED":
                        replay_cmd = self.format_batch_replay_command(r)
                        if bdir.exists(): shutil.rmtree(bdir)
                        r.update({"status": "CANCELLED", "ended_at": now_iso, "error_reason": "stopped_by_user", "pid": 0, "exit_code": 0, "launch_command": replay_cmd}); print(f"🔁 [REPLAY COMMAND] {replay_cmd}")
                self.write_queue_parquet_atomic(rows)
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return stopped_pid

    def render_batch_status(self: Any, lot_query: Optional[str] = None, default_window: int = 10) -> str:
        if int(default_window) < 1: raise ValueError(f"[ORCH-BATCH-01] Default status window must be >= 1, got {default_window}.")
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir, archived_dir = batches_root / "data/batches", batches_root / "data/batches/_archive"
        rank_key: Any = lambda r: (float(r["queue_rank"]), int(r["lot"]), int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r["batch_id"]))
        rows, active_pid = sorted(self.read_queue_rows(ensure_exists=True), key=rank_key), self.get_active_worker_pid()
        rank_by_id, queued_cnt, ext_dir, is_default_window = {str(r["batch_id"]): i for i, r in enumerate(rows, start=1)}, sum(1 for r in rows if r["status"] == "QUEUED"), None, not (lot_query and lot_query.strip())
        if lot_query and lot_query.strip() and "," not in lot_query:
            cand, allowed_parents = Path(lot_query.strip()), {batches_dir.resolve(), archived_dir.resolve(), (batches_dir / "archived").resolve()}
            if cand.is_dir() and (not batches_dir.exists() or cand.resolve().parent not in allowed_parents): ext_dir = cand
        q_tuples: List[Tuple[str, ...]] = []
        if ext_dir is not None:
            ext_pid: Optional[int] = None
            if (epf := ext_dir / "batch.pid").is_file() and (txt := epf.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                try: os.kill(int(txt), 0); ext_pid = int(txt)
                except OSError: ext_pid = None
            status_hdr, detail_dirs = (f"🟢 [BATCH STATUS] Active batch runner PID={ext_pid} (RUNNING) | Target: {ext_dir.name}" if ext_pid is not None else f"⚪ [BATCH STATUS] Batch {ext_dir.name} (IDLE / FINISHED)"), [ext_dir]
        else:
            status_hdr = f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {queued_cnt} QUEUED" if active_pid is not None else f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {queued_cnt} QUEUED"
            detail_dirs, win_rows = [], []
            if lot_query and lot_query.strip(): win_rows = sorted(self.resolve_batch_targets(lot_query, rows=rows), key=rank_key); detail_dirs = [self.resolve_batch_dir(r) for r in win_rows]
            elif rows:
                n = min(int(default_window), len(rows)); anchor = next((i for i, r in enumerate(rows) if r["status"] == "RUNNING"), next((i for i, r in enumerate(rows) if r["status"] in ("FAILED", "ABORTED", "QUEUED")), None))
                win_rows = rows[-n:] if anchor is None else rows[(start := max(0, min(anchor if n == 1 else max(0, anchor - 1), len(rows) - n))) : start + n]
                run_row = next((r for r in rows if r["status"] == "RUNNING"), None)
                if run_row is not None and (self.resolve_batch_dir(run_row) / "batch_state.parquet").is_file(): detail_dirs = [self.resolve_batch_dir(run_row)]
                elif (fb_dir := next((self.resolve_batch_dir(r) for r in reversed(rows) if r["status"] != "CANCELLED" and (self.resolve_batch_dir(r) / "batch_state.parquet").is_file()), None)) is not None: detail_dirs = [fb_dir]
            for r in win_rows:
                bdir, t_val = self.resolve_batch_dir(r), str(r.get("target") or "").strip()
                if not t_val and (plan_p := bdir / "batch_plan.yaml").is_file():
                    try:
                        pl = yaml.safe_load(plan_p.read_text(encoding="utf-8", errors="replace"))
                        if isinstance(pl, dict): t_val = str(pl.get("target") or "").strip()
                    except (OSError, yaml.YAMLError): pass
                if not t_val and (m_lc := _LAUNCH_TARGET_RE.search(str(r.get("launch_command") or ""))): t_val = m_lc.group(1).strip()
                if not t_val and (m_o1 := _OPT1_TARGET_RE.search(str(r["batch_id"]))): t_val = m_o1.group(1).strip()
                q_tuples.append((str(rank_by_id[str(r["batch_id"])]), f"lot{int(r['lot'])}.{int(r.get('lot_minor') or 0)}", t_val or DEFAULT_TARGET_NAME, str(r["batch_id"]), self.resolve_om_type(bdir, row=r), str(r["status"]), str(r["missions_count"]), str(r["inv_model"]), str(r["run_model"]), str(r["started_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", *self.summarize_batch_telemetry(bdir), self.summarize_batch_kv_telemetry(bdir), str(r["exit_code"])))
        detail_out: List[str] = []
        for detail_dir in detail_dirs:
            d_row = next((q for q in rows if str(q["batch_id"]) == detail_dir.name), None)
            if (detail_dir / "batch_state.parquet").is_file():
                detail_out.extend([f"📋 [BATCH DETAIL] {detail_dir.name}", format_ascii_table(_DETAIL_STATUS_HEADERS, [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), self.resolve_om_type(detail_dir, row=d_row, step_row=r), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", *self.summarize_batch_telemetry(detail_dir, step_row=r), self.summarize_batch_kv_telemetry(detail_dir, step_row=r), str(r["commit_sha"]), str(r["exit_code"])) for r in pq.read_table(detail_dir / "batch_state.parquet").to_pylist()])])
                if hasattr(self, "summarize_batch_self_heal") and (sh_summary := self.summarize_batch_self_heal(detail_dir)): detail_out.append(sh_summary)
                if (kv_summary := self.summarize_batch_kv_telemetry(detail_dir, detail=True)): detail_out.append(kv_summary)
            elif d_row is not None and not bool(d_row.get("materialized", True)):
                detail_out.append(f"📋 [BATCH DETAIL] {detail_dir.name}\n⏳ [JIT {d_row['status']}] Not materialized yet | build_id={d_row.get('build_id') or '-'} | missions={d_row['mission_ids']} | paths={d_row.get('enqueued_paths') or '-'}" + (f" | error={d_row['error_reason']}" if d_row.get("error_reason") else ""))
        hyg_info = self.inspect_brain_store_hygiene() if hasattr(self, "inspect_brain_store_hygiene") else {}
        hyg_warn = str(hyg_info.get("warning") or "") if isinstance(hyg_info, dict) else ""
        if ext_dir is not None:
            base_txt = "\n".join([status_hdr, *detail_out])
            return (base_txt + "\n" + hyg_warn) if (hyg_warn and len((base_txt + "\n" + hyg_warn).encode("utf-8")) <= 4096) else base_txt
        while True:
            base_txt = "\n".join([status_hdr, format_ascii_table(_QUEUE_STATUS_HEADERS, q_tuples) if q_tuples else "⚪ [BATCH STATUS] No batch found in data/batches/.", *detail_out])
            cand_txt = (base_txt + "\n" + hyg_warn) if hyg_warn else base_txt
            if not is_default_window or len(cand_txt.encode("utf-8")) <= 4096 or len(q_tuples) <= 1: break
            q_tuples = q_tuples[1:]
        final_txt = (base_txt + "\n" + hyg_warn) if (hyg_warn and len((base_txt + "\n" + hyg_warn).encode("utf-8")) <= 4096) else base_txt
        return (final_txt.encode("utf-8")[:4093].decode("utf-8", errors="ignore").rstrip() + "...") if (is_default_window and len(final_txt.encode("utf-8")) > 4096) else final_txt

    def resolve_batch_log_path(self: Any, batch_ref: Optional[str] = None) -> Path:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir, rows, raw = batches_root / "data/batches", self.read_queue_rows(ensure_exists=False), (batch_ref or "").strip()
        if raw:
            for cand in (Path(raw), batches_root / raw, self.root_dir / raw, batches_dir / raw, batches_dir / "_archive" / raw, batches_dir / "archived" / raw):
                if (log_p := cand / "batch_master.log").is_file(): return log_p
            try: targets = self.resolve_batch_targets(raw, rows=rows)
            except ValueError as exc:
                if "matched 0" in str(exc): raise FileNotFoundError(f"[ORCH-BATCH-01] Batch '{batch_ref}' not found in batch_queue.parquet.") from exc
                raise ValueError(str(exc) if "[ORCH-BATCH-01]" in str(exc) else f"[ORCH-BATCH-01] {exc}") from exc
            if len(targets) == 1:
                if (m_row := targets[0])["status"] == "CANCELLED": raise FileNotFoundError(f"[ORCH-BATCH-01] Cannot tail CANCELLED batch '{m_row['batch_id']}'.")
                if not (log_p := self.resolve_batch_dir(m_row) / "batch_master.log").is_file():
                    raise FileNotFoundError(f"[ORCH-BATCH-01] JIT QUEUED batch '{m_row['batch_id']}' is not materialized yet (batch_master.log not created yet): {log_p.as_posix()}" if (not bool(m_row.get("materialized", True)) and m_row["status"] == "QUEUED") else f"[ORCH-BATCH-01] batch_master.log not found for batch '{m_row['batch_id']}': {log_p.as_posix()}")
                return log_p
            rows = targets
        for cand_row in ([r for r in rows if r["status"] == "RUNNING"] + [r for r in reversed(rows) if r["status"] != "CANCELLED"]):
            if (log_p := self.resolve_batch_dir(cand_row) / "batch_master.log").is_file(): return log_p
        jit_q = next((r for r in rows if r["status"] == "QUEUED" and not bool(r.get("materialized", True))), None)
        raise FileNotFoundError(f"[ORCH-BATCH-01] JIT QUEUED batch '{jit_q['batch_id']}' is not materialized yet (batch_master.log not created yet)." if jit_q is not None else f"[ORCH-BATCH-01] No non-CANCELLED batch with an existing batch_master.log found{f' for selection {batch_ref!r}' if raw else ' in batch_queue.parquet'}.")
