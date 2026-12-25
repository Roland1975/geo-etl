# tools/mixins/batch_scheduler/mixin_batch_hierarchy.py
"""[ORCH-BATCH-01] Hierarchical lot <major>.<minor> parsing, queue_rank priority ordering, and LOT_CONTEXT.md writer mixin."""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from tools.base_tool import format_build_id, parse_build_seq, parse_lot_from_name as _parse_lot_from_name


class BatchHierarchyMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing <major>.<minor> parsing, queue_rank ordering, and LOT_CONTEXT.md generation."""

    @staticmethod
    def parse_lot_from_name(name: str) -> Optional[Tuple[int, int]]:
        clean = Path(str(name or "").strip().rstrip("/")).name
        return _parse_lot_from_name(clean) if clean else None

    def detect_next_lot_minor(self: Any, major: int, q_rows: Optional[List[Dict[str, Any]]] = None) -> int:
        target_major = int(major)
        if target_major <= 0:
            raise ValueError(f"[ORCH-BATCH-01] major lot number must be strictly positive, got {major}.")
        batches_root = getattr(self, "repo_root", self.root_dir)
        batches_dir = batches_root / "data/batches"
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
                for pat in (f"*_lot{target_major}*", f"b*-lot{target_major}*"):
                    for d in root.glob(pat):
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
        build_id = str(plan_payload.get("build_id") or "").strip() or (
            self.get_current_build_id(batch_dir=batch_dir) if hasattr(self, "get_current_build_id") else format_build_id(0, major, minor)
        )
        target_name = str(plan_payload.get("target") or "geo-etl").strip() or "geo-etl"
        target_root_rel = str(plan_payload.get("target_root_rel") or ".").strip() or "."
        docker_c = str(plan_payload.get("docker_container") or "").strip() or "none"
        raw_omt = plan_payload.get("om_targets")
        om_targets_val = (
            ",".join(str(x).strip() for x in raw_omt if str(x).strip())
            if isinstance(raw_omt, (list, tuple))
            else str(raw_omt or "").strip()
        )
        omt_suffix = f" | **om_targets**: `{om_targets_val}`" if om_targets_val else ""
        lines: List[str] = [
            f"<!-- {batch_path}/LOT_CONTEXT.md -->",
            f"# Lot Context — lot{major}.{minor} ({batch_id})",
            f"- **batch_id**: `{batch_id}` | **build_id**: `{build_id}` | **lot**: `{major}` | **lot_minor**: `{minor}` | **spawn_depth**: `{spawn_depth}`",
            f"- **parent_batch_id**: `{parent_bid}` | **parent_lot**: `{parent_lot}` | **parent_report**: `{parent_rep}`",
            f"- **inv_model**: `{inv_m}` | **run_model**: `{run_m}` | **created_at**: `{created_at}`",
            f"- **target**: `{target_name}` | **target_root**: `{target_root_rel}` | **docker_container**: `{docker_c}`{omt_suffix}",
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

    def order_queue_rows(
        self: Any,
        rows: List[Dict[str, Any]],
        insert_row: Optional[Dict[str, Any]] = None,
        head: bool = False,
        after_batch_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        after_bid = str(after_batch_id or "").strip()
        if head and after_bid:
            raise ValueError("[ORCH-BATCH-01] Fail-Fast: --head and --after are mutually exclusive.")
        ins_bid = str(insert_row["batch_id"]) if insert_row is not None else ""
        existing: List[Dict[str, Any]] = [dict(r) for r in rows if not ins_bid or str(r["batch_id"]) != ins_bid]
        lot_min_fn: Any = lambda r: (
            int(r["lot_minor"])
            if r.get("lot_minor") is not None
            else (p[1] if (p := self.parse_lot_from_name(str(r.get("batch_id") or ""))) is not None else 0)
        )
        by_id: Dict[str, Dict[str, Any]] = {str(r["batch_id"]): r for r in existing}
        df_key: Any = lambda r: (
            (
                int(by_id[str(r.get("parent_batch_id") or "")]["lot"]),
                lot_min_fn(by_id[str(r.get("parent_batch_id") or "")]),
                str(by_id[str(r.get("parent_batch_id") or "")].get("queued_at") or ""),
                str(r.get("parent_batch_id") or ""),
                1,
                int(r["lot"]),
                lot_min_fn(r),
                str(r.get("queued_at") or ""),
                str(r["batch_id"]),
            )
            if (
                int(r.get("spawn_depth") or 0) > 0
                and str(r.get("parent_batch_id") or "") in by_id
                and str(r.get("parent_batch_id") or "") != str(r["batch_id"])
            )
            else (int(r["lot"]), lot_min_fn(r), str(r.get("queued_at") or ""), str(r["batch_id"]), 0, 0, 0, "", "")
        )
        has_ranked = any(r.get("queue_rank") is not None and float(r["queue_rank"]) > 0.0 for r in existing)
        if not has_ranked:
            ordered: List[Dict[str, Any]] = sorted(existing, key=df_key)
        else:
            ranked = sorted(
                [r for r in existing if r.get("queue_rank") is not None and float(r["queue_rank"]) > 0.0],
                key=lambda r: (float(r["queue_rank"]), int(r["lot"]), lot_min_fn(r), str(r.get("queued_at") or ""), str(r["batch_id"])),
            )
            unranked = sorted(
                [r for r in existing if r.get("queue_rank") is None or float(r["queue_rank"]) <= 0.0],
                key=df_key,
            )
            ordered = list(ranked)
            for u in unranked:
                p_bid = str(u.get("parent_batch_id") or "")
                p_idx = next((i for i, r in enumerate(ordered) if str(r["batch_id"]) == p_bid), None) if (int(u.get("spawn_depth") or 0) > 0 and p_bid) else None
                if p_idx is not None:
                    ins_i = p_idx + 1
                    while ins_i < len(ordered) and str(ordered[ins_i].get("parent_batch_id") or "") == p_bid:
                        ins_i += 1
                    ordered.insert(ins_i, u)
                else:
                    ordered.append(u)
        if insert_row is not None:
            ins = dict(insert_row)
            if head:
                first_q = next((i for i, r in enumerate(ordered) if str(r.get("status") or "") == "QUEUED"), None)
                if first_q is not None:
                    ordered.insert(first_q, ins)
                else:
                    ordered.append(ins)
            elif after_bid:
                anchor_idx = next((i for i, r in enumerate(ordered) if str(r["batch_id"]) == after_bid), None)
                if anchor_idx is None:
                    raise ValueError(f"[ORCH-BATCH-01] Fail-Fast: --after anchor batch '{after_bid}' not found in batch_queue.parquet.")
                ordered.insert(anchor_idx + 1, ins)
            elif int(ins.get("spawn_depth") or 0) > 0 and (p_bid := str(ins.get("parent_batch_id") or "")):
                p_idx = next((i for i, r in enumerate(ordered) if str(r["batch_id"]) == p_bid), None)
                if p_idx is not None:
                    ins_i = p_idx + 1
                    while ins_i < len(ordered) and str(ordered[ins_i].get("parent_batch_id") or "") == p_bid:
                        ins_i += 1
                    ordered.insert(ins_i, ins)
                else:
                    ordered.append(ins)
            else:
                ordered.append(ins)
        for idx, r in enumerate(ordered):
            r["queue_rank"] = float((idx + 1) * 100)
            if not str(r.get("build_id") or "").strip():
                seq = parse_build_seq(str(r.get("batch_id") or ""))
                r["build_id"] = format_build_id(seq if seq is not None else (idx + 1), int(r["lot"]), lot_min_fn(r))
        return ordered
