# tools/mixins/batch_scheduler/mixin_batch_archive.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Multi-status batch archiving (data/batches/_archive/) & 3-digit OM ID migration mixin."""

import fcntl, os, re, shutil, subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq, yaml

from core.utils.utils_stats import format_ascii_table
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL

_LOT_TOK_RE, _LOT_DIR_NUM_RE = re.compile(r"^_?(?:lot)?(\d+)$", re.IGNORECASE), re.compile(r"_lot(\d+)$")
_STEP_DIR_ANY_RE, _STEP_DIR_2D_RE = re.compile(r"^(\d{2})__(\d{1,3})_([a-z0-9_]+)$"), re.compile(r"\b(\d{2})__(\d{2})_([a-z0-9_]+)\b")
_MISSION_2D_RE, _MISSION_PATH_2D_RE = re.compile(r"^(\d{2})_([a-z0-9_]+)\.md$"), re.compile(r"docs/missions/(\d{2})_([a-z0-9_]+\.md)")
_IDS_ATTR_RE, _JSON_SID_RE = re.compile(r'ids="([^"]+)"'), re.compile(r'"source_id"\s*:\s*"(\d{2})"')
_ACTIVE_STATUSES = ("RUNNING", "RUNNING_INV", "RUNNING_RUN")


class BatchArchiveMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing parse_lot_selection, archive_batches & migrate_om_ids_to_3_digits."""

    @staticmethod
    def parse_lot_selection(lot_query: str) -> List[int]:
        raw = (lot_query or "").strip()
        if not raw: raise ValueError("[TOOL-DEVEX-07] Lot selection cannot be empty (e.g. '1-55' or '10,12,15-20').")
        lots: Set[int] = set()
        for tok in raw.split(","):
            part = tok.strip()
            if not part: raise ValueError(f"[TOOL-DEVEX-07] Empty token in lot selection '{lot_query}'.")
            if "-" in part:
                bounds = part.split("-")
                if len(bounds) != 2: raise ValueError(f"[TOOL-DEVEX-07] Malformed lot range '{part}' in '{lot_query}'.")
                m_a, m_b = _LOT_TOK_RE.match(bounds[0].strip()), _LOT_TOK_RE.match(bounds[1].strip())
                if m_a is None or m_b is None: raise ValueError(f"[TOOL-DEVEX-07] Malformed lot range '{part}' in '{lot_query}'.")
                a, b = int(m_a.group(1)), int(m_b.group(1))
                if a <= 0 or b <= 0 or a > b: raise ValueError(f"[TOOL-DEVEX-07] Invalid lot range '{part}' (expected 1 <= start <= end).")
                lots.update(range(a, b + 1))
            else:
                m_one = _LOT_TOK_RE.match(part)
                if m_one is None or int(m_one.group(1)) <= 0: raise ValueError(f"[TOOL-DEVEX-07] Invalid lot identifier '{part}' in '{lot_query}'.")
                lots.add(int(m_one.group(1)))
        return sorted(lots)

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
        lot_set = set(self.parse_lot_selection(lot_query))
        batches_dir, archive_dir = self.root_dir / "data/batches", self.root_dir / "data/batches/_archive"
        if not batches_dir.is_dir(): raise ValueError(f"[TOOL-DEVEX-07] No batches directory found: {batches_dir.as_posix()}")
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                rows = pq.read_table(q_path).to_pylist() if q_path.is_file() else self.bootstrap_queue_from_batches()
                active_pid = self.get_active_worker_pid()
                targets: List[Tuple[Optional[Dict[str, Any]], Path, int, str, str]] = []
                seen_bids: Set[str] = set()
                for r in rows:
                    lot_n, bid, st = int(r["lot"]), str(r["batch_id"]), str(r.get("status") or "").upper()
                    if lot_n in lot_set and st != "ARCHIVED":
                        sdir = self.resolve_batch_dir(r)
                        if sdir.parent.name not in ("_archive", "archived"):
                            targets.append((r, sdir, lot_n, bid, st)); seen_bids.add(bid)
                for d in sorted(batches_dir.glob("*_lot*")):
                    if d.is_dir() and d.name not in seen_bids and (m_d := _LOT_DIR_NUM_RE.search(d.name)) and int(m_d.group(1)) in lot_set:
                        targets.append((None, d, int(m_d.group(1)), d.name, "UNTRACKED")); seen_bids.add(d.name)
                if not targets: raise ValueError(f"[TOOL-DEVEX-07] No archivable batches found for selection '{lot_query}'.")
                targets.sort(key=lambda t: (t[2], t[3]))
                for q_row, src_dir, _, bid, st in targets:
                    if st in _ACTIVE_STATUSES: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot archive active batch '{bid}' (status='{st}').")
                    pid_alive = False
                    if (pid_p := src_dir / "batch.pid").is_file() and (raw_p := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                        try: os.kill(int(raw_p), 0); pid_alive = True
                        except OSError: pid_alive = False
                    if pid_alive: raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot archive batch '{bid}' with live batch.pid.")
                    if (st_p := src_dir / "batch_state.parquet").is_file():
                        s_rows = pq.read_table(st_p).to_pylist()
                        if any(str(sr.get("status", "")) in ("RUNNING_INV", "RUNNING_RUN") for sr in s_rows) and (active_pid is not None or pid_alive):
                            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Cannot archive batch '{bid}' with active RUNNING_INV/RUNNING_RUN step.")
                    if src_dir.exists() and src_dir.resolve().parent != batches_dir.resolve():
                        raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Refusing to archive directory outside data/batches: {src_dir.as_posix()}")
                    if (archive_dir / bid).exists():
                        raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Archive destination already exists: {(archive_dir / bid).as_posix()}")
                archived_mids: Set[str] = set().union(*(self._extract_lot_mission_ids(sd, qr) for qr, sd, _, _, _ in targets))
                remaining_mids: Set[str] = set()
                for r in rows:
                    if str(r["batch_id"]) not in seen_bids and str(r.get("status") or "").upper() not in ("ARCHIVED", "CANCELLED"):
                        remaining_mids.update(self._extract_lot_mission_ids(self.resolve_batch_dir(r), r))
                for d in batches_dir.glob("*_lot*"):
                    if d.is_dir() and d.name not in seen_bids: remaining_mids.update(self._extract_lot_mission_ids(d, None))
                missions_dir = self.root_dir / "docs/missions"
                exclusive_mids = sorted(archived_mids - remaining_mids)
                mission_files = [mf for mid in exclusive_mids if missions_dir.is_dir() for mf in sorted(missions_dir.glob(f"{mid}_*.md")) if mf.is_file()]
                table_rows: List[Tuple[str, ...]] = []; total_bytes = sum(mf.stat().st_size for mf in mission_files)
                for q_row, src_dir, lot_n, bid, st in targets:
                    dir_bytes = sum(f.stat().st_size for f in src_dir.rglob("*") if f.is_file()) if src_dir.is_dir() else 0
                    total_bytes += dir_bytes
                    lot_mids = sorted(self._extract_lot_mission_ids(src_dir, q_row))
                    table_rows.append((f"lot{lot_n}", bid, st, ",".join(lot_mids) or "-", f"{dir_bytes / 1048576.0:.3f}"))
                total_mib = round(total_bytes / 1048576.0, 3)
                print(f"🔍 [DRY-RUN] Batch archive preview ({len(targets)} lot(s), {len(mission_files)} mission file(s), {total_mib:.3f} MiB)" if dry_run else f"📦 [BATCH ARCHIVED] {len(targets)} lot(s) -> data/batches/_archive/ ({len(mission_files)} mission file(s), {total_mib:.3f} MiB)")
                print(format_ascii_table(("LOT", "BATCH_ID", "STATUS", "MISSIONS", "SIZE_MIB"), table_rows))
                if mission_files: print("📄 Missions -> docs/missions/_archive/: " + ", ".join(mf.name for mf in mission_files))
                if not dry_run:
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    for q_row, src_dir, lot_n, bid, _ in targets:
                        dst_dir, new_bp = archive_dir / bid, f"data/batches/_archive/{bid}"
                        if src_dir.exists(): shutil.move(str(src_dir), str(dst_dir))
                        if (dst_dir / "batch_state.parquet").is_file():
                            s_rows = pq.read_table(dst_dir / "batch_state.parquet").to_pylist()
                            for sr in s_rows: sr["batch_path"] = new_bp
                            self.write_state_parquet_atomic(dst_dir, s_rows)
                        if q_row is not None: q_row.update({"status": "ARCHIVED", "pid": 0, "batch_path": new_bp})
                        else:
                            lot_mids = sorted(self._extract_lot_mission_ids(dst_dir, None))
                            rows.append({"batch_id": bid, "lot": lot_n, "status": "ARCHIVED", "missions_count": len(lot_mids), "mission_ids": ",".join(lot_mids), "inv_model": DEFAULT_AGY_INV_MODEL, "run_model": DEFAULT_AGY_RUN_MODEL, "queued_at": "", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": new_bp, "launch_command": self.format_batch_replay_command(dst_dir)})
                    rows.sort(key=lambda r: (int(r["lot"]), str(r["queued_at"]), str(r["batch_id"]))); self.write_queue_parquet_atomic(rows)
                    if mission_files:
                        m_arch_dir = missions_dir / "_archive"; m_arch_dir.mkdir(parents=True, exist_ok=True)
                        for mf in mission_files: shutil.move(str(mf), str(m_arch_dir / mf.name))
                return {"dry_run": dry_run, "lots_archived": [t[2] for t in targets], "batch_ids": [t[3] for t in targets], "statuses": {t[3]: t[4] for t in targets}, "missions_archived": [mf.name for mf in mission_files], "total_size_mib": total_mib}
            finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def migrate_om_ids_to_3_digits(self: Any, dry_run: bool = False, skip_active_lot: bool = True) -> Dict[str, Any]:
        missions_renamed, step_dirs_renamed, plans_updated, state_parquets_updated, queue_rows_updated = 0, 0, 0, 0, 0
        skipped_active_lots: List[str] = []
        pad_ids = lambda s: ",".join(f"{int(t.strip()):03d}" if t.strip().isdigit() else t.strip() for t in s.split(",") if t.strip())
        rewrite_txt = lambda txt: _JSON_SID_RE.sub(r'"source_id": "0\1"', _MISSION_PATH_2D_RE.sub(r"docs/missions/0\1_\2", _STEP_DIR_2D_RE.sub(r"\1__0\2_\3", _IDS_ATTR_RE.sub(lambda m: f'ids="{pad_ids(m.group(1))}"', txt))))
        missions_dir = self.root_dir / "docs/missions"
        if missions_dir.is_dir():
            for mf in sorted(missions_dir.glob("*.md")):
                if (m_f := _MISSION_2D_RE.match(mf.name)):
                    new_name, dst = f"0{m_f.group(1)}_{m_f.group(2)}.md", missions_dir / f"0{m_f.group(1)}_{m_f.group(2)}.md"
                    missions_renamed += 1
                    if not dry_run:
                        trk = subprocess.run(["git", "ls-files", "--error-unmatch", f"docs/missions/{mf.name}"], cwd=str(self.root_dir), capture_output=True, check=False)
                        if not (trk.returncode == 0 and subprocess.run(["git", "mv", f"docs/missions/{mf.name}", f"docs/missions/{new_name}"], cwd=str(self.root_dir), capture_output=True, check=False).returncode == 0):
                            os.replace(mf, dst)
                        lines = dst.read_text(encoding="utf-8").splitlines(keepends=True)
                        if lines and lines[0].strip() == f"# docs/missions/{mf.name}":
                            lines[0] = f"# docs/missions/{new_name}\n"; dst.write_text("".join(lines), encoding="utf-8")
        batches_dir = self.root_dir / "data/batches"; q_path = batches_dir / "batch_queue.parquet"
        q_status_by_id: Dict[str, str] = {str(r["batch_id"]): str(r.get("status") or "").upper() for r in pq.read_table(q_path).to_pylist()} if q_path.is_file() else {}
        if batches_dir.is_dir():
            scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
            for bdir in sorted(d for root in scan_roots for d in root.glob("*_lot*") if d.is_dir()):
                pid_alive = False
                if (pid_p := bdir / "batch.pid").is_file() and (raw_p := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                    try: os.kill(int(raw_p), 0); pid_alive = True
                    except OSError: pid_alive = False
                if skip_active_lot and (pid_alive or q_status_by_id.get(bdir.name) in _ACTIVE_STATUSES):
                    skipped_active_lots.append(bdir.name); continue
                for sub in sorted(bdir.iterdir()):
                    if sub.is_dir() and (m_sd := _STEP_DIR_ANY_RE.match(sub.name)) and len(m_sd.group(2)) == 2:
                        step_dirs_renamed += 1
                        if not dry_run: os.replace(sub, bdir / f"{m_sd.group(1)}__0{m_sd.group(2)}_{m_sd.group(3)}")
                if (plan_p := bdir / "batch_plan.yaml").is_file() and isinstance(plan := yaml.safe_load(plan_p.read_text(encoding="utf-8")), dict):
                    changed = False
                    if isinstance(plan.get("launch_command"), str) and (n_lc := rewrite_txt(plan["launch_command"])) != plan["launch_command"]:
                        plan["launch_command"], changed = n_lc, True
                    for m_item in (plan.get("missions") or []):
                        if isinstance(m_item, dict):
                            if (sid := str(m_item.get("source_id") or "")).isdigit() and len(sid) == 2: m_item["source_id"], changed = f"{int(sid):03d}", True
                            for fld in ("step_dir", "source_file", "prompt_file", "report_file"):
                                if isinstance(m_item.get(fld), str) and (nv := rewrite_txt(m_item[fld])) != m_item[fld]: m_item[fld], changed = nv, True
                    if changed:
                        plans_updated += 1
                        if not dry_run:
                            tmp_p = bdir / f"batch_plan.yaml.tmp.{os.getpid()}"
                            tmp_p.write_text(yaml.safe_dump(plan, sort_keys=False, allow_unicode=True), encoding="utf-8"); os.replace(tmp_p, plan_p)
                for txt_p in [bdir / "batch_plan_command.txt", bdir / "run_batch.sh", *sorted(bdir.glob("*.json"))]:
                    if txt_p.is_file() and (new_t := rewrite_txt(old_t := txt_p.read_text(encoding="utf-8", errors="replace"))) != old_t and not dry_run:
                        tmp_f = bdir / f"{txt_p.name}.tmp.{os.getpid()}"; tmp_f.write_text(new_t, encoding="utf-8")
                        if txt_p.name == "run_batch.sh": os.chmod(tmp_f, 0o755)
                        os.replace(tmp_f, txt_p)
                if (st_p := bdir / "batch_state.parquet").is_file():
                    s_tbl = pq.read_table(st_p); s_rows = s_tbl.to_pylist(); s_changed = len(s_tbl.schema.names) < 13
                    for sr in s_rows:
                        if (sid := str(sr.get("source_id") or "")).isdigit() and len(sid) == 2: sr["source_id"], s_changed = f"{int(sid):03d}", True
                        if isinstance(sr.get("launch_command"), str) and (nlc := rewrite_txt(sr["launch_command"])) != sr["launch_command"]: sr["launch_command"], s_changed = nlc, True
                    if s_changed:
                        state_parquets_updated += 1
                        if not dry_run: self.write_state_parquet_atomic(bdir, s_rows); pq.read_table(st_p)
        if q_path.is_file():
            with open(batches_dir / "batch_queue.lock", "a+", encoding="utf-8") as lock_f:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
                try:
                    q_rows = pq.read_table(q_path).to_pylist()
                    for r in q_rows:
                        old_mids, old_lc = str(r.get("mission_ids") or ""), str(r.get("launch_command") or "")
                        new_mids, new_lc = (pad_ids(old_mids) if old_mids else ""), rewrite_txt(old_lc)
                        if new_mids != old_mids or new_lc != old_lc:
                            r["mission_ids"], r["launch_command"] = new_mids, new_lc; queue_rows_updated += 1
                    if queue_rows_updated > 0 and not dry_run: self.write_queue_parquet_atomic(q_rows); pq.read_table(q_path)
                finally: fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return {"missions_renamed": missions_renamed, "step_dirs_renamed": step_dirs_renamed, "plans_updated": plans_updated, "state_parquets_updated": state_parquets_updated, "queue_rows_updated": queue_rows_updated, "skipped_active_lots": skipped_active_lots}
