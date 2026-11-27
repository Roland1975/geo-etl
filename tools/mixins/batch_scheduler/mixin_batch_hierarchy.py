# tools/mixins/batch_scheduler/mixin_batch_hierarchy.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Hierarchical lot <major>.<minor> parsing & LOT_CONTEXT.md writer mixin."""

import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

_LOT_SUFFIX_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")


class BatchHierarchyMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing <major>.<minor> lot parsing & LOT_CONTEXT.md generation."""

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
