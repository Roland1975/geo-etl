# tools/mixins/batch_scheduler/mixin_batch_admin.py
"""[ORCH-BATCH-01] Atomic Parquet batch administration (reconcile, update status, archive, and delete) mixin."""

from datetime import datetime
import fcntl
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from tools.base_tool import now_brussels
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL

VALID_ADMIN_UPDATE_STATUSES = ("DONE", "FAILED", "CANCELLED", "QUEUED", "ABORTED", "PENDING", "ARCHIVED")
_ACTIVE_BATCH_STATUSES = ("RUNNING", "RUNNING_INV", "RUNNING_RUN")


class BatchAdminMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing resolve_batch_target, reconcile_aborted_batch_state, update_batch_status, and delete_batch."""

    def reconcile_aborted_batch_state(self: Any, batch_dir: Path, ended_at: Optional[str] = None, exit_code: int = -15, target_status: str = "ABORTED", include_pending: Optional[bool] = None) -> int:
        norm_target = (target_status or "ABORTED").strip().upper()
        if norm_target not in ("ABORTED", "FAILED"):
            raise ValueError(f"[ORCH-BATCH-01] Invalid reconcile target_status '{target_status}'. Allowed: ABORTED, FAILED.")
        state_p = batch_dir / "batch_state.parquet"
        if not state_p.is_file():
            return 0
        inc_pend = (norm_target == "ABORTED") if include_pending is None else bool(include_pending)
        active_statuses = ("RUNNING_INV", "RUNNING_RUN", "PENDING") if inc_pend else ("RUNNING_INV", "RUNNING_RUN")
        s_rows = pq.read_table(state_p).to_pylist()
        end_ts = str(ended_at or "").strip() or now_brussels().strftime("%Y-%m-%d %H:%M:%S")
        changed = 0
        for r in s_rows:
            if str(r.get("status") or "").strip().upper() in active_statuses:
                r["status"], r["ended_at"], r["exit_code"] = norm_target, end_ts, int(exit_code)
                if r.get("started_at"):
                    try:
                        dt_s, dt_e = datetime.strptime(str(r["started_at"]), "%Y-%m-%d %H:%M:%S"), datetime.strptime(end_ts, "%Y-%m-%d %H:%M:%S")
                        r["duration_s"] = round(max(0.0, (dt_e - dt_s).total_seconds()), 2)
                    except ValueError:
                        pass
                else:
                    r["duration_s"] = 0.0
                changed += 1
        if changed > 0:
            self.write_state_parquet_atomic(batch_dir, s_rows)
        return changed

    def resolve_batch_target(self: Any, lot_query: str, rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        if "," in (lot_query or ""):
            raise ValueError(f"[ORCH-BATCH-01] Single batch target expected, got multi-lot query '{lot_query}'.")
        targets = self.resolve_batch_targets(lot_query, rows=rows)
        if len(targets) != 1:
            matched_ids = ", ".join(str(r["batch_id"]) for r in targets)
            raise ValueError(f"[ORCH-BATCH-01] Single batch target expected for '{lot_query}', matched {len(targets)} batches: {matched_ids}. Specify lot<N>.<minor> or full batch_id.")
        return targets[0]

    def update_batch_status(self: Any, lot_query: str, new_status: str) -> Dict[str, Any]:
        req_status = (new_status or "").strip().upper()
        if req_status not in VALID_ADMIN_UPDATE_STATUSES:
            raise ValueError(f"[ORCH-BATCH-01] Invalid target status '{new_status}'. Allowed: {', '.join(VALID_ADMIN_UPDATE_STATUSES)}.")
        queue_status = "QUEUED" if req_status == "PENDING" else req_status
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"
        archived_dir = batches_dir / "_archive"
        batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                targets = self.resolve_batch_targets(lot_query, rows=rows)
                active_pid = self.get_active_worker_pid()
                allowed_parents = {batches_dir.resolve(), archived_dir.resolve(), (batches_dir / "archived").resolve()}
                prepared: List[Tuple[Dict[str, Any], Path, List[Dict[str, Any]]]] = []
                for target in targets:
                    batch_id, old_status = str(target["batch_id"]), str(target["status"])
                    if old_status in _ACTIVE_BATCH_STATUSES:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot update active batch '{batch_id}' (status='{old_status}'); run 'make batch-stop' first.")
                    src_dir = self.resolve_batch_dir(target)
                    if src_dir.exists() and src_dir.resolve().parent not in allowed_parents:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to update batch directory outside data/batches: {src_dir.as_posix()}")
                    state_p, pid_p = src_dir / "batch_state.parquet", src_dir / "batch.pid"
                    s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist() if state_p.is_file() else []
                    if any(str(r.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for r in s_rows):
                        batch_pid_alive = False
                        if pid_p.is_file() and (raw_pid := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                            try:
                                os.kill(int(raw_pid), 0); batch_pid_alive = True
                            except OSError:
                                batch_pid_alive = False
                        is_owner_worker = active_pid is not None and int(target.get("pid") or 0) == active_pid
                        if is_owner_worker or batch_pid_alive:
                            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot update batch '{batch_id}' with active RUNNING_INV/RUNNING_RUN step; run 'make batch-stop' first.")
                    if queue_status == "ARCHIVED":
                        dst_chk = archived_dir / batch_id
                        if src_dir.exists() and src_dir.resolve() != dst_chk.resolve() and dst_chk.exists():
                            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Archive destination already exists: {dst_chk.as_posix()}")
                    elif old_status == "ARCHIVED":
                        dst_chk = batches_dir / batch_id
                        if src_dir.exists() and src_dir.resolve() != dst_chk.resolve() and dst_chk.exists():
                            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Restore destination already exists: {dst_chk.as_posix()}")
                    prepared.append((target, src_dir, s_rows))
                now_iso = now_brussels().strftime("%Y-%m-%d %H:%M:%S")
                updated: List[Dict[str, Any]] = []
                for target, src_dir, s_rows in prepared:
                    batch_id, old_status = str(target["batch_id"]), str(target["status"])
                    launch_cmd = self.format_batch_replay_command(target)
                    if queue_status == "ARCHIVED":
                        archived_dir.mkdir(parents=True, exist_ok=True)
                        dst_dir = archived_dir / batch_id
                        if src_dir.exists() and src_dir.resolve() != dst_dir.resolve():
                            shutil.move(str(src_dir), str(dst_dir))
                        new_bp = f"data/batches/_archive/{batch_id}"
                    elif old_status == "ARCHIVED":
                        dst_dir = batches_dir / batch_id
                        if src_dir.exists() and src_dir.resolve() != dst_dir.resolve():
                            shutil.move(str(src_dir), str(dst_dir))
                        new_bp = f"data/batches/{batch_id}"
                    else:
                        dst_dir = src_dir
                        new_bp = str(target.get("batch_path") or f"data/batches/{batch_id}")
                    if queue_status == "ARCHIVED":
                        target.update({"status": "ARCHIVED", "pid": 0, "batch_path": new_bp, "launch_command": launch_cmd})
                    elif queue_status == "DONE":
                        target.update({"status": "DONE", "exit_code": 0, "error_reason": "", "pid": 0, "ended_at": target.get("ended_at") or now_iso, "batch_path": new_bp, "launch_command": launch_cmd})
                    elif queue_status == "FAILED":
                        target.update({"status": "FAILED", "exit_code": 1, "error_reason": target.get("error_reason") or "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso, "batch_path": new_bp, "launch_command": launch_cmd})
                    elif queue_status == "CANCELLED":
                        target.update({"status": "CANCELLED", "exit_code": 0, "error_reason": "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso, "batch_path": new_bp, "launch_command": launch_cmd})
                    elif queue_status == "ABORTED":
                        target.update({"status": "ABORTED", "exit_code": 130, "error_reason": "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso, "batch_path": new_bp, "launch_command": launch_cmd})
                    else:
                        target.update({"status": "QUEUED", "exit_code": 0, "error_reason": "", "pid": 0, "started_at": "", "ended_at": "", "duration_s": 0.0, "batch_path": new_bp, "launch_command": launch_cmd})
                    if (dst_dir / "batch_state.parquet").is_file() and (queue_status in ("DONE", "QUEUED", "ARCHIVED") or old_status == "ARCHIVED"):
                        for r in s_rows:
                            r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL)
                            r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
                            r["batch_path"], r["launch_command"] = new_bp, launch_cmd
                            if queue_status == "DONE" and r.get("status") != "DONE":
                                r["status"], r["exit_code"] = "DONE", 0
                                r["started_at"], r["ended_at"] = r.get("started_at") or now_iso, r.get("ended_at") or now_iso
                            elif queue_status == "QUEUED" and r.get("status") != "DONE":
                                r["status"], r["exit_code"], r["ended_at"] = "PENDING", 0, ""
                        self.write_state_parquet_atomic(dst_dir, s_rows)
                    print(f"🔄 [BATCH UPDATED] {batch_id}: {old_status} -> {queue_status}")
                    updated.append({**dict(target), "old_status": old_status})
                self.write_queue_parquet_atomic(rows)
                if len(updated) == 1:
                    return updated[0]
                return {"count": len(updated), "status": queue_status, "batch_ids": [u["batch_id"] for u in updated], "updated": updated}
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def delete_batch(self: Any, lot_query: str) -> Dict[str, Any]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"
        archived_dir = batches_dir / "_archive"
        batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                targets = self.resolve_batch_targets(lot_query, rows=rows)
                active_pid = self.get_active_worker_pid()
                allowed_parents = {batches_dir.resolve(), archived_dir.resolve(), (batches_dir / "archived").resolve()}
                prepared: List[Tuple[Dict[str, Any], Path, str]] = []
                for target in targets:
                    batch_id, cur_status = str(target["batch_id"]), str(target["status"])
                    if cur_status in _ACTIVE_BATCH_STATUSES:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot delete active batch '{batch_id}' (status='{cur_status}'); run 'make batch-stop' first.")
                    if cur_status == "QUEUED" and active_pid is not None:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot delete QUEUED batch '{batch_id}' while worker PID={active_pid} is active; run 'make batch-cancel' or 'make batch-stop' first.")
                    target_dir = self.resolve_batch_dir(target)
                    state_p, pid_p = target_dir / "batch_state.parquet", target_dir / "batch.pid"
                    s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist() if state_p.is_file() else []
                    if any(str(r.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for r in s_rows):
                        batch_pid_alive = False
                        if pid_p.is_file() and (raw_pid := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                            try:
                                os.kill(int(raw_pid), 0); batch_pid_alive = True
                            except OSError:
                                batch_pid_alive = False
                        is_owner_worker = active_pid is not None and int(target.get("pid") or 0) == active_pid
                        if is_owner_worker or batch_pid_alive:
                            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot delete batch '{batch_id}' with active RUNNING_INV/RUNNING_RUN step; run 'make batch-stop' first.")
                    if target_dir.exists() and target_dir.resolve().parent not in allowed_parents:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to delete directory outside data/batches: {target_dir.as_posix()}")
                    replay_cmd = self.format_batch_replay_command(target)
                    prepared.append((target, target_dir, replay_cmd))
                del_ids = {str(t["batch_id"]) for t, _, _ in prepared}
                remaining_rows = [r for r in rows if str(r["batch_id"]) not in del_ids]
                self.write_queue_parquet_atomic(remaining_rows)
                deleted: List[Dict[str, Any]] = []
                for target, target_dir, replay_cmd in prepared:
                    batch_id = str(target["batch_id"])
                    if target_dir.exists():
                        shutil.rmtree(target_dir, ignore_errors=True)
                    print(f"🗑️ [BATCH DELETED] {batch_id}")
                    print(f"🔁 [REPLAY COMMAND] {replay_cmd}")
                    deleted.append({**dict(target), "replay_command": replay_cmd})
                if len(deleted) == 1:
                    return deleted[0]
                return {"count": len(deleted), "batch_ids": [d["batch_id"] for d in deleted], "deleted": deleted, "replay_commands": [d["replay_command"] for d in deleted]}
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
