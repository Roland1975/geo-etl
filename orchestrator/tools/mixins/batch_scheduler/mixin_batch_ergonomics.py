# tools/mixins/batch_scheduler/mixin_batch_ergonomics.py
"""[ORCH-BATCH-01] Batch path resolution, multi-lot Option-1/legacy targeting, and replay command mixin."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import pyarrow.parquet as pq
import yaml

from tools.base_tool import parse_lot_from_name
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import DEFAULT_AGY_INV_MODEL, DEFAULT_AGY_RUN_MODEL
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

_LOT_PREFIX_RE = re.compile(r"^_?(?:lot|[a-z]+)")
_LOT_BOUND_RE = re.compile(r"^_?(?:lot)?(\d+)(?:\.(\d+))?$", re.IGNORECASE)
_LOT_UNIT_RE = re.compile(r"^(\d+)(?:\.(\d+))?$")
_OPTION1_ID_RE = re.compile(r"^b\d{1,5}-lot\d+(?:\.\d+)?(?:__.*)?$", re.IGNORECASE)


class BatchErgonomicsMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing archived path resolution, multi-lot targeting, and replay commands."""

    def resolve_batch_dir(self: Any, batch_ref: Any) -> Path:
        batches_root = getattr(self, "repo_root", self.root_dir)
        if isinstance(batch_ref, dict):
            batch_id = str(batch_ref.get("batch_id") or "").strip()
            raw_path = str(batch_ref.get("batch_path") or "").strip()
            status = str(batch_ref.get("status") or "").strip().upper()
        else:
            batch_id, raw_path, status = str(batch_ref or "").strip(), "", ""
        if raw_path:
            cand = Path(raw_path)
            cand_p = cand if cand.is_absolute() else batches_root / cand
            if cand_p.is_dir():
                return cand_p
        active_p = batches_root / "data/batches" / batch_id
        if batch_id and active_p.is_dir():
            return active_p
        arch_p = batches_root / "data/batches/_archive" / batch_id
        if batch_id and arch_p.is_dir():
            return arch_p
        legacy_p = batches_root / "data/batches/archived" / batch_id
        if batch_id and legacy_p.is_dir():
            return legacy_p
        return arch_p if status == "ARCHIVED" else active_p

    def resolve_batch_targets(
        self: Any,
        lot_query: str,
        rows: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        raw = (lot_query or "").strip()
        if not raw:
            raise ValueError("[ORCH-BATCH-01] Batch identifier (lot/id) is required.")
        has_open_end = raw.endswith(",")
        raw_parts = raw.split(",")[:-1] if has_open_end else raw.split(",")
        tokens: List[str] = []
        for p in raw_parts:
            tok = p.strip()
            if not tok:
                raise ValueError(f"[ORCH-BATCH-01] Empty token in lot selection '{lot_query}'.")
            tokens.append(tok)
        self_any: Any = self
        q_rows = rows if rows is not None else self_any.read_queue_rows(ensure_exists=True)
        row_key: Any = lambda r: (
            int(r["lot"]),
            int(r["lot_minor"]) if r.get("lot_minor") is not None else (p[1] if (p := parse_lot_from_name(str(r["batch_id"]))) is not None else 0),
        )
        selected: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, tok in enumerate(tokens):
            is_open_tok = has_open_end and idx == len(tokens) - 1
            if is_open_tok:
                m_open = _LOT_BOUND_RE.match(tok)
                if m_open is None or int(m_open.group(1)) <= 0:
                    raise ValueError(f"[ORCH-BATCH-01] Invalid open-ended lot lower bound '{tok},' in '{lot_query}' (expected '<N>[.<M>],' or 'lot<N>[.<M>],' with N >= 1).")
                min_pair = (int(m_open.group(1)), int(m_open.group(2)) if m_open.group(2) is not None else 0)
                matched_rows = [r for r in q_rows if row_key(r) >= min_pair]
                if not matched_rows:
                    raise ValueError(f"[ORCH-BATCH-01] Open-ended batch target '{tok},' matched 0 batches (lot >= {min_pair[0]}.{min_pair[1]}) in batch_queue.parquet.")
            else:
                ref_name = Path(tok).name
                exact = [
                    r for r in q_rows
                    if str(r["batch_id"]) in (tok, ref_name)
                    or (str(r.get("build_id") or "").strip() and str(r.get("build_id") or "").strip() in (tok, ref_name))
                ]
                if len(exact) == 1:
                    matched_rows = exact
                elif len(exact) > 1:
                    matched_ids = ", ".join(str(r["batch_id"]) for r in exact)
                    raise ValueError(f"[ORCH-BATCH-01] Ambiguous batch target '{tok}' matched {len(exact)} batches: {matched_ids}. Specify full batch_id.")
                elif "-" in tok and _OPTION1_ID_RE.match(tok) is None:
                    bounds = tok.split("-")
                    if len(bounds) != 2:
                        raise ValueError(f"[ORCH-BATCH-01] Malformed lot range '{tok}' in '{lot_query}'.")
                    m_a, m_b = _LOT_BOUND_RE.match(bounds[0].strip()), _LOT_BOUND_RE.match(bounds[1].strip())
                    if m_a is None or m_b is None:
                        raise ValueError(f"[ORCH-BATCH-01] Malformed lot range '{tok}' in '{lot_query}'.")
                    a_pair = (int(m_a.group(1)), int(m_a.group(2)) if m_a.group(2) is not None else 0)
                    b_pair = (int(m_b.group(1)), int(m_b.group(2)) if m_b.group(2) is not None else 999999)
                    if a_pair[0] <= 0 or b_pair[0] <= 0 or a_pair > b_pair:
                        raise ValueError(f"[ORCH-BATCH-01] Invalid lot range '{tok}' (expected 1 <= start <= end).")
                    matched_rows = [r for r in q_rows if a_pair <= row_key(r) <= b_pair]
                    if not matched_rows:
                        raise ValueError(f"[ORCH-BATCH-01] Batch range '{tok}' matched 0 batches in batch_queue.parquet.")
                else:
                    norm = _LOT_PREFIX_RE.sub("", tok.lower())
                    m_unit = _LOT_UNIT_RE.fullmatch(norm)
                    if m_unit is not None:
                        u_maj = int(m_unit.group(1))
                        if u_maj <= 0:
                            raise ValueError(f"[ORCH-BATCH-01] Invalid lot target '{tok}' in '{lot_query}' (expected lot >= 1).")
                        if m_unit.group(2) is None:
                            matches = [r for r in q_rows if row_key(r)[0] == u_maj]
                            if not matches:
                                raise ValueError(f"[ORCH-BATCH-01] Batch target '{tok}' matched 0 batches in batch_queue.parquet.")
                            keys = [row_key(r) for r in matches]
                            if len(keys) != len(set(keys)):
                                matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
                                raise ValueError(f"[ORCH-BATCH-01] Ambiguous batch target '{tok}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id.")
                            matched_rows = sorted(matches, key=lambda r: (row_key(r)[0], row_key(r)[1], str(r.get("queued_at") or ""), str(r["batch_id"])))
                        else:
                            u_min = int(m_unit.group(2))
                            matches = [r for r in q_rows if row_key(r) == (u_maj, u_min)]
                            if not matches:
                                raise ValueError(f"[ORCH-BATCH-01] Batch target '{tok}' matched 0 batches in batch_queue.parquet.")
                            if len(matches) > 1:
                                matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
                                raise ValueError(f"[ORCH-BATCH-01] Ambiguous batch target '{tok}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id.")
                            matched_rows = matches
                    else:
                        matches = [r for r in q_rows if str(r["batch_id"]).endswith(tok)]
                        if not matches:
                            raise ValueError(f"[ORCH-BATCH-01] Batch target '{tok}' matched 0 batches in batch_queue.parquet.")
                        if len(matches) > 1:
                            matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
                            raise ValueError(f"[ORCH-BATCH-01] Ambiguous batch target '{tok}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id.")
                        matched_rows = matches
            for match_row in matched_rows:
                bid = str(match_row["batch_id"])
                if bid not in seen_ids:
                    seen_ids.add(bid)
                    selected.append(match_row)
        return selected

    @staticmethod
    def build_batch_plan_command(
        ids_str: str, inv_model: str, run_model: str, runs_str: Optional[str] = None,
        target_runs: Optional[List[Dict[str, str]]] = None, effort: Optional[str] = None,
        timeout: Optional[float] = None, idle_timeout: Optional[float] = None,
        target: Optional[str] = None, om_targets: Optional[Any] = None,
    ) -> str:
        ids_clean = ",".join(t.strip() for t in (ids_str or "").split(",") if t.strip())
        cmd = f'make batch-plan ids="{ids_clean}" inv_model="{inv_model}" run_model="{run_model}"'
        resolved_ids = [str(r["run_id"]).strip() for r in (target_runs or []) if isinstance(r, dict) and str(r.get("run_id") or "").strip()]
        if (runs_str and runs_str.strip()) or len(resolved_ids) > 1:
            runs_val = ",".join(resolved_ids) if resolved_ids else (runs_str or "").strip()
            if runs_val:
                cmd += f' runs="{runs_val}"'
        if effort and effort.strip():
            cmd += f' effort="{effort.strip().lower()}"'
        if timeout is not None:
            cmd += f' timeout="{timeout}"'
        if idle_timeout is not None:
            cmd += f' idle_timeout="{idle_timeout}"'
        clean_t = str(target or "").strip()
        if clean_t and clean_t != DEFAULT_TARGET_NAME:
            cmd += f' target="{clean_t}"'
        if isinstance(om_targets, (list, tuple)):
            clean_omt = ",".join(str(t).strip() for t in om_targets if str(t).strip())
        else:
            clean_omt = ",".join(t.strip() for t in str(om_targets or "").split(",") if t.strip())
        if clean_omt:
            cmd += f' om_targets="{clean_omt}"'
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
        inv_m = str(row.get("inv_model") or plan.get("inv_model") or plan.get("model") or (s_rows[0].get("inv_model") if s_rows else "") or DEFAULT_AGY_INV_MODEL)
        run_m = str(row.get("run_model") or plan.get("run_model") or plan.get("model") or (s_rows[0].get("run_model") if s_rows else "") or DEFAULT_AGY_RUN_MODEL)
        raw_tr = plan.get("target_runs")
        t_runs: List[Dict[str, str]] = [r for r in raw_tr if isinstance(r, dict)] if isinstance(raw_tr, list) else []
        return self.build_batch_plan_command(
            ids_str, inv_m, run_m, target_runs=t_runs, timeout=plan.get("timeout"),
            idle_timeout=plan.get("idle_timeout"), target=str(plan.get("target") or "").strip() or None,
            om_targets=plan.get("om_targets"),
        )
