# tools/mixins/batch_scheduler/mixin_batch_archive.py
"""[ORCH-BATCH-01] Multi-status batch archiving (data/batches/_archive/) mixin."""

import fcntl, gzip, os, re, shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq, yaml

from tools.base_tool import format_ascii_table, parse_lot_from_name
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL

_STEP_DIR_ANY_RE = re.compile(r"^(\d{2})__(\d{1,3})_([a-z0-9_]+)$")
_ACTIVE_STATUSES = ("RUNNING", "RUNNING_INV", "RUNNING_RUN")


class BatchArchiveMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing archive_batches for Option-1 and legacy batch directories."""

    @staticmethod
    def _extract_lot_mission_ids(batch_dir: Optional[Path], q_row: Optional[Dict[str, Any]]) -> Set[str]:
        mids: Set[str] = set()
        if q_row is not None and q_row.get("mission_ids"):
            mids.update(f"{int(t):03d}" for tok in str(q_row["mission_ids"]).split(",") if (t := tok.strip()).isdigit())
        if batch_dir is not None and batch_dir.is_dir():
            if (state_p := batch_dir / "batch_state.parquet").is_file():
                mids.update(f"{int(sid):03d}" for sr in pq.read_table(state_p).to_pylist() if (sid := str(sr.get("source_id") or "").strip()).isdigit())
            if (plan_p := batch_dir / "batch_plan.yaml").is_file():
                loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("missions"), list):
                    mids.update(f"{int(sid):03d}" for m in loaded["missions"] if isinstance(m, dict) and (sid := str(m.get("source_id") or "").strip()).isdigit())
            mids.update(f"{int(m_sd.group(2)):03d}" for sub in batch_dir.iterdir() if sub.is_dir() and (m_sd := _STEP_DIR_ANY_RE.match(sub.name)))
        return mids

    def archive_batches(self: Any, lot_query: str, dry_run: bool = False) -> Dict[str, Any]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir, archive_dir = batches_root / "data/batches", batches_root / "data/batches/_archive"
        if not batches_dir.is_dir():
            raise ValueError(f"[ORCH-BATCH-01] No batches directory found: {batches_dir.as_posix()}")
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                active_pid = self.get_active_worker_pid()
                tracked_ids = {str(r["batch_id"]) for r in rows}
                untracked_dirs = sorted({d for pat in ("b*-lot*", "*_lot*") for d in batches_dir.glob(pat) if d.is_dir()})
                untracked_rows = [
                    {"batch_id": d.name, "lot": p_d[0], "lot_minor": p_d[1], "status": "UNTRACKED", "batch_path": f"data/batches/{d.name}"}
                    for d in untracked_dirs
                    if d.name not in tracked_ids and (p_d := parse_lot_from_name(d.name)) is not None
                ]
                resolved = self.resolve_batch_targets(lot_query, rows=rows + untracked_rows)
                targets: List[Tuple[Optional[Dict[str, Any]], Path, int, int, str, str]] = []
                for r in resolved:
                    lot_n, bid, st = int(r["lot"]), str(r["batch_id"]), str(r.get("status") or "").upper()
                    p_b = parse_lot_from_name(bid)
                    lot_min = int(r["lot_minor"]) if r.get("lot_minor") is not None else (p_b[1] if p_b is not None else 0)
                    if st != "ARCHIVED":
                        sdir = self.resolve_batch_dir(r)
                        if sdir.parent.name not in ("_archive", "archived"):
                            targets.append((r if bid in tracked_ids else None, sdir, lot_n, lot_min, bid, st))
                if not targets:
                    raise ValueError(f"[ORCH-BATCH-01] No archivable batches found for selection '{lot_query}'.")
                targets.sort(key=lambda t: (t[2], t[3], t[4]))
                for q_row, src_dir, _, _, bid, st in targets:
                    if st in _ACTIVE_STATUSES:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot archive active batch '{bid}' (status='{st}').")
                    pid_alive = False
                    if (pid_p := src_dir / "batch.pid").is_file() and (raw_p := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                        try:
                            os.kill(int(raw_p), 0); pid_alive = True
                        except OSError:
                            pid_alive = False
                    if pid_alive:
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot archive batch '{bid}' with live batch.pid.")
                    if (st_p := src_dir / "batch_state.parquet").is_file():
                        s_rows = pq.read_table(st_p).to_pylist()
                        is_owner_worker = active_pid is not None and q_row is not None and int(q_row.get("pid") or 0) == active_pid
                        if any(str(sr.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for sr in s_rows) and (is_owner_worker or pid_alive):
                            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Cannot archive batch '{bid}' with active RUNNING_INV/RUNNING_RUN step.")
                    if src_dir.exists() and src_dir.resolve().parent != batches_dir.resolve():
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Refusing to archive directory outside data/batches: {src_dir.as_posix()}")
                    if (archive_dir / bid).exists():
                        raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: Archive destination already exists: {(archive_dir / bid).as_posix()}")
                table_rows: List[Tuple[str, ...]] = []; total_bytes, saved_bytes, compressed_raw_logs = 0, 0, 0
                if not dry_run:
                    archive_dir.mkdir(parents=True, exist_ok=True)
                for q_row, src_dir, lot_n, lot_min, bid, st in targets:
                    dir_bytes = sum(f.stat().st_size for f in src_dir.rglob("*") if f.is_file()) if src_dir.is_dir() else 0
                    total_bytes += dir_bytes; lot_saved = 0
                    lot_mids = sorted(self._extract_lot_mission_ids(src_dir, q_row))
                    if not dry_run:
                        dst_dir, new_bp = archive_dir / bid, f"data/batches/_archive/{bid}"
                        if src_dir.exists():
                            shutil.move(str(src_dir), str(dst_dir))
                        for raw_f in (sorted(dst_dir.rglob("*_raw.log")) if dst_dir.is_dir() else []):
                            orig_sz, gz_p, tmp_gz = raw_f.stat().st_size, raw_f.with_name(f"{raw_f.name}.gz"), raw_f.with_name(f"{raw_f.name}.gz.tmp.{os.getpid()}")
                            with open(raw_f, "rb") as src_f, gzip.open(tmp_gz, "wb", compresslevel=6) as dst_f:
                                shutil.copyfileobj(src_f, dst_f)
                            os.replace(tmp_gz, gz_p); raw_f.unlink()
                            lot_saved += max(0, orig_sz - gz_p.stat().st_size); compressed_raw_logs += 1
                        saved_bytes += lot_saved
                        if (dst_dir / "batch_state.parquet").is_file():
                            s_rows = pq.read_table(dst_dir / "batch_state.parquet").to_pylist()
                            for sr in s_rows:
                                sr["batch_path"] = new_bp
                            self.write_state_parquet_atomic(dst_dir, s_rows)
                        if q_row is not None:
                            q_row.update({"status": "ARCHIVED", "pid": 0, "batch_path": new_bp})
                        else:
                            lot_mids = sorted(self._extract_lot_mission_ids(dst_dir, None))
                            rows.append({"batch_id": bid, "lot": lot_n, "lot_minor": lot_min, "parent_lot": 0, "status": "ARCHIVED", "missions_count": len(lot_mids), "mission_ids": ",".join(lot_mids), "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": new_bp, "launch_command": self.format_batch_replay_command(dst_dir)})
                    table_rows.append((f"lot{lot_n}.{lot_min}", bid, st, ",".join(lot_mids) or "-", f"{dir_bytes / 1048576.0:.3f}", "-" if dry_run else f"{lot_saved / 1048576.0:.3f}"))
                if not dry_run:
                    self.write_queue_parquet_atomic(rows)
                total_mib, saved_mib = round(total_bytes / 1048576.0, 3), round(saved_bytes / 1048576.0, 3)
                print(f"🔍 [DRY-RUN] Batch archive preview ({len(targets)} lot(s), {total_mib:.3f} MiB)" if dry_run else f"📦 [BATCH ARCHIVED] {len(targets)} lot(s) -> data/batches/_archive/ ({total_mib:.3f} MiB, {compressed_raw_logs} raw log(s) gzipped, saved {saved_mib:.3f} MiB)")
                print(format_ascii_table(("LOT", "BATCH_ID", "STATUS", "MISSIONS", "SIZE_MIB", "SAVED_MIB"), table_rows))
                return {"dry_run": dry_run, "lots_archived": [t[2] for t in targets], "lot_labels_archived": [f"lot{t[2]}.{t[3]}" for t in targets], "batch_ids": [t[4] for t in targets], "statuses": {t[4]: t[5] for t in targets}, "total_size_mib": total_mib, "compressed_raw_logs": compressed_raw_logs, "saved_mib": saved_mib}
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
