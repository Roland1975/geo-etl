# tools/mixins/batch_scheduler/mixin_batch_control.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Batch queue cancellation, active worker stop, multi-lot status & log resolver mixin."""

from datetime import datetime
import fcntl, os, shutil, signal, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq

from core.utils.utils_stats import format_ascii_table


class BatchControlMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing cancel_batch, stop_active_batch, render_batch_status & resolve_batch_log_path."""

    def cancel_batch(self: Any, batch_ref: str) -> Dict[str, Any]:
        raw = (batch_ref or "").strip()
        if not raw: raise ValueError("[TOOL-DEVEX-07] Batch identifier is required for cancel_batch.")
        batches_dir = self.root_dir / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                try: targets = self.resolve_batch_targets(raw, rows=rows)
                except ValueError as exc:
                    if "matched 0" in str(exc): raise FileNotFoundError(f"[TOOL-DEVEX-07] Batch '{batch_ref}' not found in batch_queue.parquet.") from exc
                    raise ValueError(str(exc) if "[TOOL-DEVEX-07]" in str(exc) else f"[TOOL-DEVEX-07] {exc}") from exc
                allowed_parents = {batches_dir.resolve(), (batches_dir / "_archive").resolve(), (batches_dir / "archived").resolve()}
                prepared: List[Tuple[Dict[str, Any], Path]] = []
                for target in targets:
                    if target["status"] == "RUNNING":
                        raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot cancel RUNNING batch '{target['batch_id']}'; use 'make batch-stop' to interrupt the active worker.")
                    if target["status"] != "QUEUED":
                        hint = f" Target a specific sub-lot (e.g. lot{int(target['lot'])}.<minor>)." if len(targets) > 1 else ""
                        raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot cancel batch '{target['batch_id']}' with status '{target['status']}' (only QUEUED batches can be cancelled).{hint}")
                    target_dir = self.resolve_batch_dir(target)
                    if target_dir.exists() and target_dir.resolve().parent not in allowed_parents:
                        raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Refusing to delete directory outside data/batches: {target_dir.as_posix()}")
                    prepared.append((target, target_dir))
                t_ids: Set[str] = {str(t["batch_id"]) for t in targets}
                t_root_lots: Set[int] = {int(t["lot"]) for t in targets if int(t.get("lot_minor") or 0) == 0}
                for r in rows:
                    if str(r["batch_id"]) not in t_ids and r["status"] == "QUEUED" and (str(r.get("parent_batch_id") or "") in t_ids or (int(r["lot"]) in t_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in t_root_lots):
                        c_dir = self.resolve_batch_dir(r)
                        if c_dir.exists() and c_dir.resolve().parent not in allowed_parents:
                            raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Refusing to delete directory outside data/batches: {c_dir.as_posix()}")
                        prepared.append((r, c_dir))
                now_iso, cancelled = datetime.now().strftime("%Y-%m-%d %H:%M:%S"), []
                for target, target_dir in prepared:
                    replay_cmd = self.format_batch_replay_command(target)
                    if target_dir.exists(): shutil.rmtree(target_dir)
                    target.update({"status": "CANCELLED", "ended_at": now_iso, "error_reason": "cancelled_by_user", "pid": 0, "exit_code": 0, "launch_command": replay_cmd})
                    print(f"🔁 [REPLAY COMMAND] {replay_cmd}")
                    cancelled.append({**dict(target), "replay_command": replay_cmd})
                self.write_queue_parquet_atomic(rows)
                return cancelled[0] if len(cancelled) == 1 else {"count": len(cancelled), "batch_ids": [c["batch_id"] for c in cancelled], "cancelled": cancelled, "replay_commands": [c["replay_command"] for c in cancelled]}
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def stop_active_batch(self: Any, lot_query: Optional[str] = None) -> Optional[int]:
        batches_dir = self.root_dir / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        allowed_parents = {batches_dir.resolve(), (batches_dir / "_archive").resolve(), (batches_dir / "archived").resolve()}
        raw_q, stopped_pid = (lot_query or "").strip(), None
        d_ids: Set[str] = set(); d_root_lots: Set[int] = set(); target_ids: Set[str] = set()
        pre_running_ids: Set[str] = set(); pre_running_root_lots: Set[int] = set()
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                active_pid = self.get_active_worker_pid()
                if raw_q:
                    direct = self.resolve_batch_targets(raw_q, rows=rows)
                    d_ids = {str(t["batch_id"]) for t in direct}
                    d_root_lots = {int(t["lot"]) for t in direct if int(t.get("lot_minor") or 0) == 0}
                    family = [r for r in rows if str(r["batch_id"]) in d_ids or str(r.get("parent_batch_id") or "") in d_ids or (int(r["lot"]) in d_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in d_root_lots]
                    target_ids = {str(r["batch_id"]) for r in family}
                    fam_running = [r for r in family if r["status"] == "RUNNING"]
                    fam_owns = active_pid is not None and any(int(r.get("pid") or 0) == active_pid for r in fam_running)
                    other_owns = active_pid is not None and any(r["status"] == "RUNNING" and str(r["batch_id"]) not in target_ids and int(r.get("pid") or 0) == active_pid for r in rows)
                    should_kill_worker = active_pid is not None and bool(fam_running) and (fam_owns or not other_owns)
                else:
                    pre_running_ids = {str(r["batch_id"]) for r in rows if r["status"] == "RUNNING"}
                    pre_running_root_lots = {int(r["lot"]) for r in rows if r["status"] == "RUNNING" and int(r.get("lot_minor") or 0) == 0}
                    should_kill_worker = active_pid is not None
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        if should_kill_worker and active_pid is not None:
            try: os.killpg(active_pid, signal.SIGTERM)
            except OSError:
                try: os.kill(active_pid, signal.SIGTERM)
                except OSError: pass
            deadline, alive = time.monotonic() + 2.0, True
            while time.monotonic() < deadline:
                try:
                    if os.waitpid(active_pid, os.WNOHANG)[0] == active_pid: alive = False; break
                except ChildProcessError: pass
                if (stat_p := Path(f"/proc/{active_pid}/stat")).is_file():
                    raw_stat = stat_p.read_text(encoding="utf-8", errors="replace"); rp = raw_stat.rfind(")")
                    if rp != -1 and len(raw_stat) > rp + 2 and raw_stat[rp + 2] == "Z": alive = False; break
                try: os.kill(active_pid, 0); time.sleep(0.05)
                except OSError: alive = False; break
            if alive:
                try: os.killpg(active_pid, signal.SIGKILL)
                except OSError:
                    try: os.kill(active_pid, signal.SIGKILL)
                    except OSError: pass
            stopped_pid = active_pid
            (batches_dir / "batch_active.pid").unlink(missing_ok=True)
        elif not raw_q: (batches_dir / "batch_active.pid").unlink(missing_ok=True)
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                now_iso, reason = datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ("stopped_by_user" if stopped_pid is not None else "stale_pid_reconciled")
                if raw_q: scope = [r for r in rows if str(r["batch_id"]) in target_ids or str(r.get("parent_batch_id") or "") in d_ids or (int(r["lot"]) in d_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in d_root_lots]
                else: scope = [r for r in rows if r["status"] == "RUNNING" or str(r["batch_id"]) in pre_running_ids or (r["status"] == "QUEUED" and (str(r.get("parent_batch_id") or "") in pre_running_ids or (int(r["lot"]) in pre_running_root_lots and int(r.get("lot_minor") or 0) > 0) or int(r.get("parent_lot") or 0) in pre_running_root_lots))]
                for r in scope:
                    if r["status"] == "QUEUED" and (q_dir := self.resolve_batch_dir(r)).exists() and q_dir.resolve().parent not in allowed_parents:
                        raise RuntimeError(f"[TOOL-DEVEX-07] Fail-Fast: Refusing to delete directory outside data/batches: {q_dir.as_posix()}")
                for r in scope:
                    bdir = self.resolve_batch_dir(r)
                    if r["status"] == "RUNNING":
                        (bdir / "batch.pid").unlink(missing_ok=True)
                        r.update({"status": "ABORTED", "ended_at": now_iso, "pid": 0, "exit_code": -15, "error_reason": reason})
                        if r.get("started_at"):
                            try: r["duration_s"] = round(max(0.0, (datetime.strptime(now_iso, "%Y-%m-%d %H:%M:%S") - datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S")).total_seconds()), 2)
                            except ValueError: pass
                        self.reconcile_aborted_batch_state(bdir, ended_at=now_iso, exit_code=-15)
                    elif r["status"] == "ABORTED":
                        (bdir / "batch.pid").unlink(missing_ok=True)
                        self.reconcile_aborted_batch_state(bdir, ended_at=str(r.get("ended_at") or "").strip() or now_iso, exit_code=-15)
                    elif r["status"] == "QUEUED":
                        replay_cmd = self.format_batch_replay_command(r)
                        if bdir.exists(): shutil.rmtree(bdir)
                        r.update({"status": "CANCELLED", "ended_at": now_iso, "error_reason": "stopped_by_user", "pid": 0, "exit_code": 0, "launch_command": replay_cmd})
                        print(f"🔁 [REPLAY COMMAND] {replay_cmd}")
                self.write_queue_parquet_atomic(rows)
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return stopped_pid

    def render_batch_status(self: Any, lot_query: Optional[str] = None, default_window: int = 10) -> str:
        if int(default_window) < 1: raise ValueError(f"[TOOL-DEVEX-07] Default status window must be >= 1, got {default_window}.")
        batches_dir, archived_dir = self.root_dir / "data/batches", self.root_dir / "data/batches/_archive"
        rank_key: Any = lambda r: (float(r["queue_rank"]), int(r["lot"]), int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r["batch_id"]))
        rows, active_pid = sorted(self.read_queue_rows(ensure_exists=True), key=rank_key), self.get_active_worker_pid()
        rank_by_id: Dict[str, int] = {str(r["batch_id"]): i for i, r in enumerate(rows, start=1)}
        queued_cnt, out, ext_dir = sum(1 for r in rows if r["status"] == "QUEUED"), [], None
        if lot_query and lot_query.strip() and "," not in lot_query:
            cand, allowed_parents = Path(lot_query.strip()), {batches_dir.resolve(), archived_dir.resolve(), (batches_dir / "archived").resolve()}
            if cand.is_dir() and (not batches_dir.exists() or cand.resolve().parent not in allowed_parents): ext_dir = cand
        if ext_dir is not None:
            ext_pid: Optional[int] = None
            if (epf := ext_dir / "batch.pid").is_file() and (txt := epf.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                try: os.kill(int(txt), 0); ext_pid = int(txt)
                except OSError: ext_pid = None
            out.append(f"🟢 [BATCH STATUS] Active batch runner PID={ext_pid} (RUNNING) | Target: {ext_dir.name}" if ext_pid is not None else f"⚪ [BATCH STATUS] Batch {ext_dir.name} (IDLE / FINISHED)")
        elif active_pid is not None: out.append(f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)")
        else: out.append(f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)")
        detail_dirs: List[Path] = [ext_dir] if ext_dir is not None else []
        if ext_dir is None:
            win_rows: List[Dict[str, Any]] = []
            if lot_query and lot_query.strip():
                win_rows = sorted(self.resolve_batch_targets(lot_query, rows=rows), key=rank_key)
                detail_dirs = [self.resolve_batch_dir(r) for r in win_rows]
            elif rows:
                n = min(int(default_window), len(rows))
                anchor = next((i for i, r in enumerate(rows) if r["status"] == "RUNNING"), None)
                if anchor is None: anchor = next((i for i, r in enumerate(rows) if r["status"] in ("FAILED", "ABORTED", "QUEUED")), None)
                if anchor is None: win_rows = rows[-n:]
                else:
                    start = anchor if n == 1 else max(0, anchor - 1); end = start + n
                    if end > len(rows): end, start = len(rows), max(0, len(rows) - n)
                    win_rows = rows[start:end]
                run_row = next((r for r in rows if r["status"] == "RUNNING"), None)
                if run_row is not None and (self.resolve_batch_dir(run_row) / "batch_state.parquet").is_file(): detail_dirs = [self.resolve_batch_dir(run_row)]
                elif (fb_dir := next((self.resolve_batch_dir(r) for r in reversed(rows) if r["status"] != "CANCELLED" and (self.resolve_batch_dir(r) / "batch_state.parquet").is_file()), None)) is not None: detail_dirs = [fb_dir]
            if win_rows:
                q_headers: Tuple[str, ...] = ("RANK", "LOT", "BATCH_ID", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "EXIT")
                q_table: List[Tuple[str, ...]] = [(str(rank_by_id[str(r["batch_id"])]), f"lot{int(r['lot'])}.{int(r.get('lot_minor') or 0)}", str(r["batch_id"]), str(r["status"]), str(r["missions_count"]), str(r["inv_model"]), str(r["run_model"]), str(r["started_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["exit_code"])) for r in win_rows]
                out.append(format_ascii_table(q_headers, q_table))
            else: out.append("⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*.")
        s_headers: Tuple[str, ...] = ("SEQ", "ID", "SLUG", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "COMMIT", "EXIT")
        for detail_dir in detail_dirs:
            if (detail_dir / "batch_state.parquet").is_file():
                s_rows = pq.read_table(detail_dir / "batch_state.parquet").to_pylist()
                s_table: List[Tuple[str, ...]] = [(str(r["seq"]), str(r["source_id"]), str(r["slug"]), str(r["status"]), str(r["started_at"]), str(r["ended_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["commit_sha"]), str(r["exit_code"])) for r in s_rows]
                out.extend([f"📋 [BATCH DETAIL] {detail_dir.name}", format_ascii_table(s_headers, s_table)])
        return "\n".join(out)

    def resolve_batch_log_path(self: Any, batch_ref: Optional[str] = None) -> Path:
        batches_dir = self.root_dir / "data/batches"
        rows, raw = self.read_queue_rows(ensure_exists=False), (batch_ref or "").strip()
        if raw:
            for cand in (Path(raw), self.root_dir / raw, batches_dir / raw, batches_dir / "_archive" / raw, batches_dir / "archived" / raw):
                if (log_p := cand / "batch_master.log").is_file(): return log_p
            try: targets = self.resolve_batch_targets(raw, rows=rows)
            except ValueError as exc:
                if "matched 0" in str(exc): raise FileNotFoundError(f"[TOOL-DEVEX-07] Batch '{batch_ref}' not found in batch_queue.parquet.") from exc
                raise ValueError(str(exc) if "[TOOL-DEVEX-07]" in str(exc) else f"[TOOL-DEVEX-07] {exc}") from exc
            if len(targets) == 1:
                m_row = targets[0]
                if m_row["status"] == "CANCELLED": raise FileNotFoundError(f"[TOOL-DEVEX-07] Cannot tail CANCELLED batch '{m_row['batch_id']}'.")
                log_p = self.resolve_batch_dir(m_row) / "batch_master.log"
                if not log_p.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-07] batch_master.log not found for batch '{m_row['batch_id']}': {log_p.as_posix()}")
                return log_p
            for cand_row in ([r for r in targets if r["status"] == "RUNNING"] + [r for r in reversed(targets) if r["status"] != "CANCELLED"]):
                if (log_p := self.resolve_batch_dir(cand_row) / "batch_master.log").is_file(): return log_p
            raise FileNotFoundError(f"[TOOL-DEVEX-07] No non-CANCELLED batch with an existing batch_master.log found for selection '{batch_ref}'.")
        for cand_row in ([r for r in rows if r["status"] == "RUNNING"] + [r for r in reversed(rows) if r["status"] != "CANCELLED"]):
            if (log_p := self.resolve_batch_dir(cand_row) / "batch_master.log").is_file(): return log_p
        raise FileNotFoundError("[TOOL-DEVEX-07] No non-CANCELLED batch with an existing batch_master.log found in batch_queue.parquet.")
