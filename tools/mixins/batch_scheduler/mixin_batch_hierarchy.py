# tools/mixins/batch_scheduler/mixin_batch_hierarchy.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hierarchical lot <major>.<minor> parsing, LOT_CONTEXT.md writer & .0 migration mixin."""

import fcntl
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq
import yaml

_LOT_SUFFIX_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")
_LEGACY_LOT_NO_MINOR_RE = re.compile(r"_lot(\d+)$")
_ACTIVE_STATUSES = ("RUNNING", "RUNNING_INV", "RUNNING_RUN")


class BatchHierarchyMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing <major>.<minor> lot parsing, LOT_CONTEXT.md generation & .0 migration."""

    @staticmethod
    def parse_lot_from_name(name: str) -> Optional[Tuple[int, int]]:
        clean = Path(str(name or "").strip().rstrip("/")).name
        m = _LOT_SUFFIX_RE.search(clean) if clean else None
        return (int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 0) if m is not None else None

    def detect_next_lot_minor(self: Any, major: int, q_rows: Optional[List[Dict[str, Any]]] = None) -> int:
        target_major = int(major)
        if target_major <= 0:
            raise ValueError(f"[TOOL-DEVEX-07] major lot number must be strictly positive, got {major}.")
        batches_dir = self.root_dir / "data/batches"
        q_path = batches_dir / "batch_queue.parquet"
        found_minors: List[int] = []
        rows_src: List[Dict[str, Any]] = q_rows if q_rows is not None else (
            pq.read_table(q_path).to_pylist() if q_path.is_file() else []
        )
        for r in rows_src:
            if r.get("lot") is not None and int(r["lot"]) == target_major:
                if r.get("lot_minor") is not None:
                    found_minors.append(int(r["lot_minor"]))
                elif (p := self.parse_lot_from_name(str(r.get("batch_id") or ""))) is not None:
                    found_minors.append(p[1])
        if batches_dir.is_dir():
            scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
            for root in scan_roots:
                for d in root.glob(f"*_lot{target_major}*"):
                    if d.is_dir() and (p := self.parse_lot_from_name(d.name)) is not None and p[0] == target_major:
                        found_minors.append(p[1])
        return max(found_minors, default=0) + 1

    def write_lot_context_md(self: Any, batch_dir: Path, plan_payload: Dict[str, Any], parent_report_rel: str = "") -> Path:
        batch_id = str(plan_payload.get("batch_id") or batch_dir.name)
        parsed = self.parse_lot_from_name(batch_id)
        major = int(plan_payload["lot"]) if plan_payload.get("lot") is not None else (parsed[0] if parsed else 0)
        minor = int(plan_payload["lot_minor"]) if plan_payload.get("lot_minor") is not None else (parsed[1] if parsed else 0)
        batch_path = str(plan_payload.get("batch_path") or f"data/batches/{batch_id}").rstrip("/")
        spawn_depth = int(plan_payload.get("spawn_depth") or 0)
        parent_bid = str(plan_payload.get("parent_batch_id") or "") or "none"
        p_parsed = self.parse_lot_from_name(parent_bid) if parent_bid != "none" else None
        parent_lot = int(plan_payload["parent_lot"]) if plan_payload.get("parent_lot") is not None else (p_parsed[0] if p_parsed else 0)
        parent_rep = parent_report_rel or str(plan_payload.get("parent_report") or "") or "none"
        inv_m = str(plan_payload.get("inv_model") or plan_payload.get("model") or "")
        run_m = str(plan_payload.get("run_model") or plan_payload.get("model") or "")
        created_at = str(plan_payload.get("created_at") or "")
        raw_m = plan_payload.get("missions")
        missions: List[Dict[str, Any]] = [m for m in raw_m if isinstance(m, dict)] if isinstance(raw_m, list) else []
        lines: List[str] = [
            f"<!-- {batch_path}/LOT_CONTEXT.md -->",
            f"# Lot Context — lot{major}.{minor} ({batch_id})",
            f"- **batch_id**: `{batch_id}` | **lot**: `{major}` | **lot_minor**: `{minor}` | **spawn_depth**: `{spawn_depth}`",
            f"- **parent_batch_id**: `{parent_bid}` | **parent_lot**: `{parent_lot}` | **parent_report**: `{parent_rep}`",
            f"- **inv_model**: `{inv_m}` | **run_model**: `{run_m}` | **created_at**: `{created_at}`",
            "", "## Missions", "| SEQ | ID | SLUG | STEP_DIR | SOURCE_FILE |", "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for m in missions:
            lines.append(f"| {m.get('seq', '')} | {m.get('source_id', '')} | {m.get('slug', '')} | {m.get('step_dir', '')} | {m.get('source_file', '')} |")
        lines.extend([
            "", "## Capsule Artifacts",
            "- `batch_plan.yaml`, `batch_state.parquet`, `batch_master.log`, `run_batch.sh`, `LOT_CONTEXT.md`",
            "- `<seq>__<id>_<slug>/{draft.md,prompt_initio.txt,final_report.md,inv_thinking.log,run_thinking.log}`",
        ])
        ctx_path, tmp_path = batch_dir / "LOT_CONTEXT.md", batch_dir / f"LOT_CONTEXT.md.tmp.{os.getpid()}"
        tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp_path, ctx_path)
        return ctx_path

    def migrate_lots_to_point_zero(self: Any, dry_run: bool = False, skip_active_lot: bool = True) -> Dict[str, Any]:
        batches_dir = self.root_dir / "data/batches"
        if not batches_dir.is_dir():
            return {"dry_run": dry_run, "dirs_renamed": 0, "plans_updated": 0, "state_parquets_updated": 0, "scripts_updated": 0, "queue_rows_updated": 0, "skipped_active_lots": []}
        lock_path, q_path = batches_dir / "batch_queue.lock", batches_dir / "batch_queue.parquet"
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                q_exists = q_path.is_file()
                schema_needs_upgrade = q_exists and len(pq.read_schema(q_path)) < 21
                q_rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist() if q_exists else []
                scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
                active_ids: Set[str] = set()
                if skip_active_lot:
                    active_ids.update(str(r["batch_id"]) for r in q_rows if str(r.get("status") or "").upper() in _ACTIVE_STATUSES)
                    for root in scan_roots:
                        for d in root.glob("*_lot*"):
                            pid_p = d / "batch.pid"
                            if d.is_dir() and pid_p.is_file() and (raw_p := pid_p.read_text(encoding="utf-8", errors="replace").strip()).isdigit():
                                try:
                                    os.kill(int(raw_p), 0)
                                    active_ids.add(d.name)
                                except OSError:
                                    pass
                skipped_active_lots: List[str] = []
                dir_renames: List[Tuple[Path, Path]] = []
                for root in scan_roots:
                    for d in sorted(root.glob("*_lot*")):
                        if not d.is_dir() or _LEGACY_LOT_NO_MINOR_RE.search(d.name) is None:
                            continue
                        if d.name in active_ids:
                            skipped_active_lots.append(d.name)
                            continue
                        dst_dir = d.with_name(f"{d.name}.0")
                        if dst_dir.exists():
                            raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Migration target already exists: {dst_dir.as_posix()}")
                        dir_renames.append((d, dst_dir))
                remap_id = lambda bid: f"{bid}.0" if (bid and bid not in active_ids and _LEGACY_LOT_NO_MINOR_RE.search(bid)) else bid
                seen_new_ids: Set[str] = set()
                for r in q_rows:
                    new_bid = remap_id(str(r.get("batch_id") or ""))
                    if new_bid in seen_new_ids:
                        raise ValueError(f"[TOOL-DEVEX-07] Fail-Fast: Migration queue batch_id collision on '{new_bid}'.")
                    seen_new_ids.add(new_bid)
                dirs_renamed, plans_updated, state_parquets_updated, scripts_updated, queue_rows_updated = 0, 0, 0, 0, 0
                for src_dir, dst_dir in dir_renames:
                    old_id, new_id = src_dir.name, dst_dir.name
                    new_bp = f"data/batches/{src_dir.parent.name}/{new_id}" if src_dir.parent.name in ("_archive", "archived") else f"data/batches/{new_id}"
                    dirs_renamed += 1
                    if not dry_run:
                        os.replace(src_dir, dst_dir)
                    work_dir = src_dir if dry_run else dst_dir
                    plan_p, st_p, sh_p = work_dir / "batch_plan.yaml", work_dir / "batch_state.parquet", work_dir / "run_batch.sh"
                    if plan_p.is_file() and isinstance((plan := yaml.safe_load(plan_p.read_text(encoding="utf-8"))), dict):
                        plans_updated += 1
                        if not dry_run:
                            p_bid = remap_id(str(plan.get("parent_batch_id") or ""))
                            p_parsed = self.parse_lot_from_name(p_bid)
                            plan["batch_id"], plan["lot_minor"], plan["batch_path"] = new_id, 0, new_bp
                            plan["parent_batch_id"], plan["parent_lot"] = p_bid, (p_parsed[0] if p_parsed is not None else 0)
                            raw_pm = plan.get("missions")
                            for m in (raw_pm if isinstance(raw_pm, list) else []):
                                if isinstance(m, dict):
                                    for k in ("prompt_file", "report_file"):
                                        if isinstance(m.get(k), str):
                                            m[k] = m[k].replace(old_id, new_id)
                            tmp_pl = work_dir / f"batch_plan.yaml.tmp.{os.getpid()}"
                            tmp_pl.write_text(yaml.safe_dump(plan, sort_keys=False, allow_unicode=True), encoding="utf-8")
                            os.replace(tmp_pl, plan_p)
                    if st_p.is_file():
                        state_parquets_updated += 1
                        if not dry_run:
                            s_rows = pq.read_table(st_p).to_pylist()
                            for sr in s_rows:
                                sr["batch_path"] = new_bp
                            self.write_state_parquet_atomic(work_dir, s_rows)
                            pq.read_table(st_p)
                    if sh_p.is_file():
                        raw_sh = sh_p.read_text(encoding="utf-8")
                        new_sh = raw_sh.replace(old_id, new_id)
                        if new_sh != raw_sh:
                            scripts_updated += 1
                            if not dry_run:
                                tmp_sh = work_dir / f"run_batch.sh.tmp.{os.getpid()}"
                                tmp_sh.write_text(new_sh, encoding="utf-8")
                                os.chmod(tmp_sh, 0o755)
                                os.replace(tmp_sh, sh_p)
                for r in q_rows:
                    old_bid = str(r.get("batch_id") or "")
                    if old_bid in active_ids:
                        skipped_active_lots.append(old_bid)
                        continue
                    new_bid, old_pbid = remap_id(old_bid), str(r.get("parent_batch_id") or "")
                    new_pbid = remap_id(old_pbid)
                    p_parsed, c_parsed = self.parse_lot_from_name(new_pbid), self.parse_lot_from_name(new_bid)
                    new_plot = p_parsed[0] if p_parsed is not None else 0
                    old_bp = str(r.get("batch_path") or "")
                    new_bp = old_bp.replace(old_bid, new_bid) if (old_bp and new_bid != old_bid) else old_bp
                    new_minor = 0 if new_bid != old_bid else (int(r["lot_minor"]) if r.get("lot_minor") is not None else (c_parsed[1] if c_parsed is not None else 0))
                    if (new_bid != old_bid) or (new_pbid != old_pbid) or (new_bp != old_bp) or (r.get("lot_minor") != new_minor) or (r.get("parent_lot") != new_plot):
                        queue_rows_updated += 1
                        if not dry_run:
                            r["batch_id"], r["parent_batch_id"], r["batch_path"], r["lot_minor"], r["parent_lot"] = new_bid, new_pbid, new_bp, new_minor, new_plot
                if (queue_rows_updated > 0 or schema_needs_upgrade) and not dry_run:
                    self.write_queue_parquet_atomic(q_rows)
                    pq.read_table(q_path)
                return {
                    "dry_run": dry_run, "dirs_renamed": dirs_renamed, "plans_updated": plans_updated,
                    "state_parquets_updated": state_parquets_updated, "scripts_updated": scripts_updated,
                    "queue_rows_updated": queue_rows_updated, "skipped_active_lots": sorted(set(skipped_active_lots)),
                }
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
