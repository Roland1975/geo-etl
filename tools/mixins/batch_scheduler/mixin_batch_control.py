# tools/mixins/batch_scheduler/mixin_batch_control.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Batch queue cancellation, active worker stop, multi-lot status & log resolver mixin."""

from datetime import datetime
import fcntl
import os
from pathlib import Path
import shutil
import signal
import time
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from core.utils.utils_stats import format_ascii_table


class BatchControlMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing cancel_batch, stop_active_batch, render_batch_status & resolve_batch_log_path."""

    def cancel_batch(self: Any, batch_ref: str) -> Dict[str, Any]:
        raw = (batch_ref or "").strip()
        if not raw:
            raise ValueError("[TOOL-DEVEX-07] Batch identifier is required for cancel_batch.")
        batches_dir = self.root_dir / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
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
                now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cancelled: List[Dict[str, Any]] = []
                for target, target_dir in prepared:
                    replay_cmd = self.format_batch_replay_command(target)
                    if target_dir.exists(): shutil.rmtree(target_dir)
                    target.update({"status": "CANCELLED", "ended_at": now_iso, "error_reason": "cancelled_by_user", "pid": 0, "exit_code": 0, "launch_command": replay_cmd})
                    print(f"🔁 [REPLAY COMMAND] {replay_cmd}")
                    cancelled.append({**dict(target), "replay_command": replay_cmd})
                self.write_queue_parquet_atomic(rows)
                return cancelled[0] if len(cancelled) == 1 else {"count": len(cancelled), "batch_ids": [c["batch_id"] for c in cancelled], "cancelled": cancelled, "replay_commands": [c["replay_command"] for c in cancelled]}
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def stop_active_batch(self: Any) -> Optional[int]:
        batches_dir = self.root_dir / "data/batches"; batches_dir.mkdir(parents=True, exist_ok=True)
        pid, stopped_pid = self.get_active_worker_pid(), None
        if pid is not None:
            try: os.killpg(pid, signal.SIGTERM)
            except OSError:
                try: os.kill(pid, signal.SIGTERM)
                except OSError: pass
            deadline, alive = time.monotonic() + 2.0, True
            while time.monotonic() < deadline:
                try:
                    if os.waitpid(pid, os.WNOHANG)[0] == pid: alive = False; break
                except ChildProcessError: pass
                stat_p = Path(f"/proc/{pid}/stat")
                if stat_p.is_file():
                    raw_stat = stat_p.read_text(encoding="utf-8", errors="replace")
                    rp = raw_stat.rfind(")")
                    if rp != -1 and len(raw_stat) > rp + 2 and raw_stat[rp + 2] == "Z": alive = False; break
                try: os.kill(pid, 0); time.sleep(0.05)
                except OSError: alive = False; break
            if alive:
                try: os.killpg(pid, signal.SIGKILL)
                except OSError:
                    try: os.kill(pid, signal.SIGKILL)
                    except OSError: pass
            stopped_pid = pid
        (batches_dir / "batch_active.pid").unlink(missing_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                reason = "stopped_by_user" if stopped_pid is not None else "stale_pid_reconciled"
                for r in rows:
                    if r["status"] == "RUNNING":
                        (self.resolve_batch_dir(r) / "batch.pid").unlink(missing_ok=True)
                        r.update({"status": "ABORTED", "ended_at": now_iso, "pid": 0, "exit_code": 130, "error_reason": reason})
                        if r.get("started_at"):
                            try:
                                dt_s, dt_e = datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S"), datetime.strptime(now_iso, "%Y-%m-%d %H:%M:%S")
                                r["duration_s"] = round(max(0.0, (dt_e - dt_s).total_seconds()), 2)
                            except ValueError: pass
                self.write_queue_parquet_atomic(rows)
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return stopped_pid

    def render_batch_status(self: Any, lot_query: Optional[str] = None, default_window: int = 10) -> str:
        if int(default_window) < 1:
            raise ValueError(f"[TOOL-DEVEX-07] Default status window must be >= 1, got {default_window}.")
        batches_dir = self.root_dir / "data/batches"
        archived_dir = batches_dir / "_archive"
        rows, active_pid = self.read_queue_rows(ensure_exists=True), self.get_active_worker_pid()
        queued_cnt, out, ext_dir = sum(1 for r in rows if r["status"] == "QUEUED"), [], None
        if lot_query and lot_query.strip() and "," not in lot_query:
            cand = Path(lot_query.strip())
            allowed_parents = {batches_dir.resolve(), archived_dir.resolve(), (batches_dir / "archived").resolve()}
            if cand.is_dir() and (not batches_dir.exists() or cand.resolve().parent not in allowed_parents):
                ext_dir = cand
        if ext_dir is not None:
            ext_pid: Optional[int] = None
            if (epf := ext_dir / "batch.pid").is_file() and (txt := epf.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                try: os.kill(int(txt), 0); ext_pid = int(txt)
                except OSError: ext_pid = None
            out.append(f"🟢 [BATCH STATUS] Active batch runner PID={ext_pid} (RUNNING) | Target: {ext_dir.name}" if ext_pid is not None else f"⚪ [BATCH STATUS] Batch {ext_dir.name} (IDLE / FINISHED)")
        elif active_pid is not None:
            out.append(f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)")
        else:
            out.append(f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)")
        detail_dirs: List[Path] = [ext_dir] if ext_dir is not None else []
        if ext_dir is None:
            win_rows: List[Dict[str, Any]] = []
            if lot_query and lot_query.strip():
                win_rows = self.resolve_batch_targets(lot_query, rows=rows)
                detail_dirs = [self.resolve_batch_dir(r) for r in win_rows]
            elif rows:
                n = min(int(default_window), len(rows))
                anchor = next((i for i, r in enumerate(rows) if r["status"] == "RUNNING"), None)
                if anchor is None: anchor = next((i for i, r in enumerate(rows) if r["status"] in ("FAILED", "ABORTED", "QUEUED")), None)
                if anchor is None: win_rows = rows[-n:]
                else:
                    start = anchor if n == 1 else max(0, anchor - 1)
                    end = start + n
                    if end > len(rows): end, start = len(rows), max(0, len(rows) - n)
                    win_rows = rows[start:end]
                run_row = next((r for r in rows if r["status"] == "RUNNING"), None)
                if run_row is not None and (self.resolve_batch_dir(run_row) / "batch_state.parquet").is_file():
                    detail_dirs = [self.resolve_batch_dir(run_row)]
                else:
                    fb_dir = next((self.resolve_batch_dir(r) for r in reversed(rows) if r["status"] != "CANCELLED" and (self.resolve_batch_dir(r) / "batch_state.parquet").is_file()), None)
                    if fb_dir is not None: detail_dirs = [fb_dir]
            if win_rows:
                q_headers: Tuple[str, ...] = ("LOT", "BATCH_ID", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "EXIT")
                q_table: List[Tuple[str, ...]] = [(f"lot{int(r['lot'])}.{int(r.get('lot_minor') or 0)}", str(r["batch_id"]), str(r["status"]), str(r["missions_count"]), str(r["inv_model"]), str(r["run_model"]), str(r["started_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["exit_code"])) for r in win_rows]
                out.append(format_ascii_table(q_headers, q_table))
            else:
                out.append("⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*.")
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
