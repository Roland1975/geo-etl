# tools/mixins/batch_scheduler/mixin_batch_ergonomics.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Batch path resolution, multi-lot targeting & replay command mixin."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import pyarrow.parquet as pq
import yaml

from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL

_LOT_PREFIX_RE = re.compile(r"^_?(?:lot|[a-z]+)")


class BatchErgonomicsMixin:
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Orthogonal mixin providing archived path resolution, multi-lot targeting and replay commands."""

    def resolve_batch_dir(self: Any, batch_ref: Any) -> Path:
        if isinstance(batch_ref, dict):
            batch_id = str(batch_ref.get("batch_id") or "").strip()
            raw_path = str(batch_ref.get("batch_path") or "").strip()
            status = str(batch_ref.get("status") or "").strip().upper()
        else:
            batch_id, raw_path, status = str(batch_ref or "").strip(), "", ""
        if raw_path:
            cand = Path(raw_path)
            cand_p = cand if cand.is_absolute() else self.root_dir / cand
            if cand_p.is_dir():
                return cand_p
        active_p = self.root_dir / "data/batches" / batch_id
        if batch_id and active_p.is_dir():
            return active_p
        arch_p = self.root_dir / "data/batches/_archive" / batch_id
        if batch_id and arch_p.is_dir():
            return arch_p
        legacy_p = self.root_dir / "data/batches/archived" / batch_id
        if batch_id and legacy_p.is_dir():
            return legacy_p
        return arch_p if status == "ARCHIVED" else active_p

    def resolve_batch_targets(
        self: Any,
        lot_query: str,
        rows: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        tokens = [t.strip() for t in (lot_query or "").split(",") if t.strip()]
        if not tokens:
            raise ValueError("[TOOL-DEVEX-07] Batch identifier (lot/id) is required.")
        q_rows = rows if rows is not None else self.read_queue_rows(ensure_exists=True)
        selected: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        for tok in tokens:
            ref_name = Path(tok).name
            exact = [r for r in q_rows if str(r["batch_id"]) in (tok, ref_name)]
            if len(exact) == 1:
                match_row = exact[0]
            else:
                norm = _LOT_PREFIX_RE.sub("", tok.strip().lower())
                suffix = f"_lot{int(norm)}" if norm.isdigit() else tok.strip()
                matches = [r for r in q_rows if str(r["batch_id"]).endswith(suffix)]
                if len(matches) == 0:
                    raise ValueError(f"[TOOL-DEVEX-07] Batch target '{tok}' matched 0 batches in batch_queue.parquet.")
                if len(matches) > 1:
                    matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
                    raise ValueError(
                        f"[TOOL-DEVEX-07] Ambiguous batch target '{tok}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id."
                    )
                match_row = matches[0]
            bid = str(match_row["batch_id"])
            if bid not in seen_ids:
                seen_ids.add(bid)
                selected.append(match_row)
        return selected

    @staticmethod
    def build_batch_plan_command(
        ids_str: str,
        inv_model: str,
        run_model: str,
        runs_str: Optional[str] = None,
        target_runs: Optional[List[Dict[str, str]]] = None,
        effort: Optional[str] = None,
    ) -> str:
        ids_clean = ",".join(t.strip() for t in (ids_str or "").split(",") if t.strip())
        cmd = f'make batch-plan ids="{ids_clean}" inv_model="{inv_model}" run_model="{run_model}"'
        resolved_ids = [
            str(r["run_id"]).strip()
            for r in (target_runs or [])
            if isinstance(r, dict) and str(r.get("run_id") or "").strip()
        ]
        if (runs_str and runs_str.strip()) or len(resolved_ids) > 1:
            runs_val = ",".join(resolved_ids) if resolved_ids else (runs_str or "").strip()
            if runs_val:
                cmd += f' runs="{runs_val}"'
        if effort and effort.strip():
            cmd += f' effort="{effort.strip().lower()}"'
        return cmd

    def format_batch_replay_command(self: Any, batch_ref: Any) -> str:
        if isinstance(batch_ref, Path):
            batch_dir, row = batch_ref, {}
        else:
            row = dict(batch_ref) if isinstance(batch_ref, dict) else {}
            batch_dir = self.resolve_batch_dir(batch_ref)
        cmd_file = batch_dir / "batch_plan_command.txt"
        if cmd_file.is_file():
            txt = cmd_file.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                return txt
        launch_cmd = str(row.get("launch_command") or "").strip()
        if launch_cmd:
            return launch_cmd
        plan: Dict[str, Any] = {}
        plan_p = batch_dir / "batch_plan.yaml"
        if plan_p.is_file():
            loaded = yaml.safe_load(plan_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                plan = loaded
        state_p = batch_dir / "batch_state.parquet"
        s_rows: List[Dict[str, Any]] = pq.read_table(state_p).to_pylist() if state_p.is_file() else []
        if s_rows and str(s_rows[0].get("launch_command") or "").strip():
            return str(s_rows[0]["launch_command"]).strip()
        raw_missions = plan.get("missions")
        plan_missions: List[Any] = raw_missions if isinstance(raw_missions, list) else []
        ids_str = (
            str(row.get("mission_ids") or "").strip()
            or ",".join(str(r.get("source_id") or "") for r in s_rows if r.get("source_id"))
            or ",".join(str(m.get("source_id") or "") for m in plan_missions if isinstance(m, dict) and m.get("source_id"))
        )
        inv_m = str(
            row.get("inv_model") or plan.get("inv_model") or plan.get("model")
            or (s_rows[0].get("inv_model") if s_rows else "") or DEFAULT_AGY_INV_MODEL
        )
        run_m = str(
            row.get("run_model") or plan.get("run_model") or plan.get("model")
            or (s_rows[0].get("run_model") if s_rows else "") or DEFAULT_AGY_RUN_MODEL
        )
        raw_tr = plan.get("target_runs")
        t_runs: List[Dict[str, str]] = [r for r in raw_tr if isinstance(r, dict)] if isinstance(raw_tr, list) else []
        return self.build_batch_plan_command(ids_str, inv_m, run_m, target_runs=t_runs)
