# tools/mixins/batch_scheduler/mixin_batch_admin.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Atomic Parquet batch administration (update status & delete) mixin."""

from datetime import datetime
import fcntl
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional
import pyarrow.parquet as pq

from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL

VALID_ADMIN_UPDATE_STATUSES = ("DONE", "FAILED", "CANCELLED", "QUEUED", "ABORTED", "PENDING")
_ACTIVE_BATCH_STATUSES = ("RUNNING", "RUNNING_INV", "RUNNING_RUN")


class BatchAdminMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing resolve_batch_target, update_batch_status & delete_batch."""

    def resolve_batch_target(
        self: Any,
        lot_query: str,
        rows: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        raw = (lot_query or "").strip()
        if not raw:
            raise ValueError("[TOOL-DEVEX-07] Batch identifier (lot/id) is required.")
        q_rows = rows if rows is not None else self.read_queue_rows(ensure_exists=True)
        ref_name = Path(raw).name
        exact = [r for r in q_rows if str(r["batch_id"]) in (raw, ref_name)]
        if len(exact) == 1:
            return exact[0]
        if raw.isdigit():
            suffix = f"_lot{int(raw)}"
        elif raw.lower().startswith("lot") and raw[3:].isdigit():
            suffix = f"_lot{int(raw[3:])}"
        elif raw.lower().startswith("_lot") and raw[4:].isdigit():
            suffix = f"_lot{int(raw[4:])}"
        else:
            suffix = raw
        matches = [r for r in q_rows if str(r["batch_id"]).endswith(suffix)]
        if len(matches) == 0:
            raise ValueError(f"[TOOL-DEVEX-07] Batch target '{lot_query}' matched 0 batches in batch_queue.parquet.")
        if len(matches) > 1:
            matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
            raise ValueError(
                f"[TOOL-DEVEX-07] Ambiguous batch target '{lot_query}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id."
            )
        return matches[0]

    def update_batch_status(self: Any, lot_query: str, new_status: str) -> Dict[str, Any]:
        req_status = (new_status or "").strip().upper()
        if req_status not in VALID_ADMIN_UPDATE_STATUSES:
            allowed = ", ".join(VALID_ADMIN_UPDATE_STATUSES)
            raise ValueError(f"[TOOL-DEVEX-07] Invalid target status '{new_status}'. Allowed: {allowed}.")
        queue_status = "QUEUED" if req_status == "PENDING" else req_status
        batches_dir = self.root_dir / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                target = self.resolve_batch_target(lot_query, rows=rows)
                batch_id, old_status = str(target["batch_id"]), str(target["status"])
                if old_status in _ACTIVE_BATCH_STATUSES:
                    raise ValueError(
                        f"[TOOL-DEVEX-07] Fail-Fast: Cannot update active batch '{batch_id}' (status='{old_status}'); run 'make batch-stop' first."
                    )
                batch_dir = batches_dir / batch_id
                state_path, pid_path = batch_dir / "batch_state.parquet", batch_dir / "batch.pid"
                s_rows: List[Dict[str, Any]] = pq.read_table(state_path).to_pylist() if state_path.is_file() else []
                if any(str(r.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for r in s_rows):
                    batch_pid_alive = False
                    if pid_path.is_file() and (raw_pid := pid_path.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                        try:
                            os.kill(int(raw_pid), 0)
                            batch_pid_alive = True
                        except OSError:
                            batch_pid_alive = False
                    if self.get_active_worker_pid() is not None or batch_pid_alive:
                        raise ValueError(
                            f"[TOOL-DEVEX-07] Fail-Fast: Cannot update batch '{batch_id}' with active RUNNING_INV/RUNNING_RUN step; run 'make batch-stop' first."
                        )
                now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                if queue_status == "DONE":
                    target.update({"status": "DONE", "exit_code": 0, "error_reason": "", "pid": 0, "ended_at": target.get("ended_at") or now_iso})
                elif queue_status == "FAILED":
                    target.update({"status": "FAILED", "exit_code": 1, "error_reason": target.get("error_reason") or "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso})
                elif queue_status == "CANCELLED":
                    target.update({"status": "CANCELLED", "exit_code": 0, "error_reason": "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso})
                elif queue_status == "ABORTED":
                    target.update({"status": "ABORTED", "exit_code": 130, "error_reason": "manual_status_update", "pid": 0, "ended_at": target.get("ended_at") or now_iso})
                else:
                    target.update({"status": "QUEUED", "exit_code": 0, "error_reason": "", "pid": 0, "started_at": "", "ended_at": "", "duration_s": 0.0})
                rows.sort(key=lambda r: (int(r["lot"]), str(r["queued_at"]), str(r["batch_id"])))
                self.write_queue_parquet_atomic(rows)
                if state_path.is_file() and queue_status in ("DONE", "QUEUED"):
                    for r in s_rows:
                        r.setdefault("inv_model", DEFAULT_AGY_INV_MODEL)
                        r.setdefault("run_model", DEFAULT_AGY_RUN_MODEL)
                        if queue_status == "DONE" and r.get("status") != "DONE":
                            r["status"], r["exit_code"] = "DONE", 0
                            r["started_at"] = r.get("started_at") or now_iso
                            r["ended_at"] = r.get("ended_at") or now_iso
                        elif queue_status == "QUEUED" and r.get("status") != "DONE":
                            r["status"], r["exit_code"], r["ended_at"] = "PENDING", 0, ""
                    self.write_state_parquet_atomic(batch_dir, s_rows)
                print(f"🔄 [BATCH UPDATED] {batch_id}: {old_status} -> {queue_status}")
                return {**dict(target), "old_status": old_status}
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def delete_batch(self: Any, lot_query: str) -> Dict[str, Any]:
        batches_dir = self.root_dir / "data/batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                target = self.resolve_batch_target(lot_query, rows=rows)
                batch_id, cur_status = str(target["batch_id"]), str(target["status"])
                if cur_status in _ACTIVE_BATCH_STATUSES:
                    raise ValueError(
                        f"[TOOL-DEVEX-07] Fail-Fast: Cannot delete active batch '{batch_id}' (status='{cur_status}'); run 'make batch-stop' first."
                    )
                active_pid = self.get_active_worker_pid()
                if cur_status == "QUEUED" and active_pid is not None:
                    raise ValueError(
                        f"[TOOL-DEVEX-07] Fail-Fast: Cannot delete QUEUED batch '{batch_id}' while worker PID={active_pid} is active; run 'make batch-cancel' or 'make batch-stop' first."
                    )
                target_dir = batches_dir / batch_id
                state_path, pid_path = target_dir / "batch_state.parquet", target_dir / "batch.pid"
                s_rows: List[Dict[str, Any]] = pq.read_table(state_path).to_pylist() if state_path.is_file() else []
                if any(str(r.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for r in s_rows):
                    batch_pid_alive = False
                    if pid_path.is_file() and (raw_pid := pid_path.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                        try:
                            os.kill(int(raw_pid), 0)
                            batch_pid_alive = True
                        except OSError:
                            batch_pid_alive = False
                    if active_pid is not None or batch_pid_alive:
                        raise ValueError(
                            f"[TOOL-DEVEX-07] Fail-Fast: Cannot delete batch '{batch_id}' with active RUNNING_INV/RUNNING_RUN step; run 'make batch-stop' first."
                        )
                if target_dir.exists() and target_dir.resolve().parent != batches_dir.resolve():
                    raise ValueError(
                        f"[TOOL-DEVEX-07] Fail-Fast: Refusing to delete directory outside data/batches: {target_dir.as_posix()}"
                    )
                remaining_rows = [r for r in rows if str(r["batch_id"]) != batch_id]
                remaining_rows.sort(key=lambda r: (int(r["lot"]), str(r["queued_at"]), str(r["batch_id"])))
                self.write_queue_parquet_atomic(remaining_rows)
                if target_dir.exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                print(f"🗑️ [BATCH DELETED] {batch_id}")
                return dict(target)
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
