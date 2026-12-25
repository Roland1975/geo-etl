# tools/mixins/batch_scheduler/mixin_batch_reports.py
"""[ORCH-BATCH-01] Batch final reports aggregator and deterministic text exporter mixin."""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from tools.base_tool import atomic_write_text, format_ascii_table
from tools.batch_status_helpers import (
    DETAIL_STATUS_HEADERS, QUEUE_STATUS_HEADERS, detect_om_type_in_files, format_detail_status_row,
    format_queue_status_row, format_worker_status_header, infer_batch_target, queue_sort_key, safe_load_yaml_dict,
)
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

_BANNER_LINE = "=" * 80
_FINISHED_STATUSES = ("DONE", "FAILED", "ABORTED", "ARCHIVED")
_VALID_OM_TYPES = ("om-plan", "om-read", "om-write")
_OM_MODE_RULES = ((_MODE_WRITE_RE, "om-write"), (_MODE_RO_PLAN_RE, "om-plan"), (_MODE_RO_PURE_RE, "om-read"))
_COMMIT_OM_MAP = {"READ_ONLY_PLAN": "om-plan", "READ_ONLY": "om-read"}


class BatchReportsMixin:
    """[ORCH-BATCH-01] Orthogonal mixin exporting batch-status, batch details, and final reports."""

    def _load_lot_step_rows(self: Any, batch_dir: Path, q_row: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        step_dir_by_seq: Dict[str, str] = {}
        plan_doc = safe_load_yaml_dict(batch_dir / "batch_plan.yaml")
        raw_missions = plan_doc.get("missions")
        plan_missions: List[Dict[str, Any]] = [m for m in raw_missions if isinstance(m, dict)] if isinstance(raw_missions, list) else []
        for mission_item in plan_missions:
            if "seq" in mission_item and "step_dir" in mission_item:
                step_dir_by_seq[str(mission_item["seq"])] = str(mission_item["step_dir"])
        state_path = batch_dir / "batch_state.parquet"
        if state_path.is_file():
            step_rows: List[Dict[str, Any]] = pq.read_table(state_path).to_pylist()
            step_rows.sort(key=lambda s: (int(str(s["seq"])) if str(s["seq"]).isdigit() else 999, str(s["seq"])))
            return step_rows, step_dir_by_seq
        if plan_missions:
            synth_rows: List[Dict[str, Any]] = [
                {
                    "seq": str(m["seq"]) if "seq" in m else f"{idx:02d}", "source_id": str(m["source_id"]) if "source_id" in m else "000",
                    "slug": str(m["slug"]) if "slug" in m else "unknown", "status": str(q_row["status"]), "started_at": "", "ended_at": "",
                    "duration_s": 0.0, "commit_sha": "", "exit_code": int(q_row["exit_code"]),
                }
                for idx, m in enumerate(plan_missions, start=1)
            ]
            synth_rows.sort(key=lambda s: (int(str(s["seq"])) if str(s["seq"]).isdigit() else 999, str(s["seq"])))
            return synth_rows, step_dir_by_seq
        return [], {}

    def _resolve_step_report_text(self: Any, batch_dir: Path, step_row: Dict[str, Any], step_dir_by_seq: Dict[str, str]) -> Tuple[Optional[str], Optional[Path]]:
        seq, source_id, slug = str(step_row["seq"]), str(step_row["source_id"]), str(step_row["slug"])
        step_dir = batch_dir / (step_dir_by_seq[seq] if seq in step_dir_by_seq else f"{seq}__{source_id}_{slug}")
        for fname in ("final_report.md", "audit_report.md"):
            cand = step_dir / fname
            if cand.is_file() and cand.stat().st_size > 0 and (content := cand.read_text(encoding="utf-8", errors="replace").strip()):
                return content, cand
        return None, None

    def resolve_om_type(self: Any, batch_dir: Path, row: Optional[Dict[str, Any]] = None, step_row: Optional[Dict[str, Any]] = None) -> str:
        batches_root = getattr(self, "repo_root", self.root_dir)
        plan_doc = safe_load_yaml_dict(batch_dir / "batch_plan.yaml")
        plan_missions: List[Dict[str, Any]] = [m for m in plan_doc.get("missions", []) if isinstance(m, dict)] if isinstance(plan_doc.get("missions"), list) else []
        if step_row is None and isinstance(plan_doc.get("om_type"), str):
            toks = [t.strip() for t in str(plan_doc["om_type"]).split(",") if t.strip()]
            if toks and all(t in _VALID_OM_TYPES for t in toks):
                return ",".join(dict.fromkeys(toks))
        row_commit = str((row or {}).get("commit_sha") or "").strip()
        enq_paths = [p.strip() for p in str((row or {}).get("enqueued_paths") or "").split(",") if p.strip()]
        items: List[Tuple[Optional[Dict[str, Any]], Optional[Path], str, str, str]] = []
        if step_row is not None:
            seq, sid, slug = str(step_row.get("seq") or ""), str(step_row.get("source_id") or ""), str(step_row.get("slug") or "")
            m_item = next((m for m in plan_missions if str(m.get("seq") or "") == seq), None)
            sd_name = str(m_item["step_dir"]) if (m_item and m_item.get("step_dir")) else f"{seq}__{sid}_{slug}"
            items = [(m_item, batch_dir / sd_name, str(step_row.get("commit_sha") or "").strip(), sid, str(m_item.get("source_file") or "") if m_item else "")]
        else:
            state_rows: List[Dict[str, Any]] = []
            if (state_path := batch_dir / "batch_state.parquet").is_file():
                try:
                    state_rows = pq.read_table(state_path).to_pylist()
                except (OSError, pa.ArrowInvalid):
                    state_rows = []
            step_commits = {str(s.get("seq") or ""): str(s.get("commit_sha") or "").strip() for s in state_rows}
            if plan_missions:
                items = [(m, batch_dir / str(m.get("step_dir") or f"{m.get('seq', '')}__{m.get('source_id', '')}_{m.get('slug', '')}"), step_commits.get(str(m.get("seq") or ""), ""), str(m.get("source_id") or ""), str(m.get("source_file") or "")) for m in plan_missions]
            elif state_rows:
                items = [(None, batch_dir / f"{s.get('seq', '')}__{s.get('source_id', '')}_{s.get('slug', '')}", str(s.get("commit_sha") or "").strip(), str(s.get("source_id") or ""), "") for s in state_rows]
            elif batch_dir.is_dir() and (s_dirs := sorted(d for d in batch_dir.iterdir() if d.is_dir() and "__" in d.name)):
                items = [(None, d, "", d.name.split("__", 1)[1].split("_", 1)[0], "") for d in s_dirs]
            elif row and (m_ids := [t.strip() for t in str(row.get("mission_ids") or "").split(",") if t.strip()]):
                for idx_m, mid in enumerate(m_ids):
                    ep = enq_paths[idx_m] if len(enq_paths) == len(m_ids) else (
                        next((p for p in enq_paths if Path(p).name.startswith(f"{int(mid):03d}_")), "") if mid.isdigit() else ""
                    )
                    items.append((None, None, "", mid, ep))
            elif enq_paths:
                items = [(None, None, "", "", ep) for ep in enq_paths]
            else:
                return _COMMIT_OM_MAP.get(row_commit, "om-write")
        found: List[str] = []
        m_roots: List[Path] = []
        if t_rel := str(plan_doc.get("target_root_rel") or "").strip():
            m_roots = [(batches_root / t_rel / "docs/missions").resolve()]
        elif hasattr(self, "resolve_target_spec"):
            inferred_t = infer_batch_target(row or {"batch_id": batch_dir.name}, batch_dir=batch_dir, default_target=DEFAULT_TARGET_NAME)
            try:
                t_spec = self.resolve_target_spec(batches_root, target_ref=inferred_t, orchestrator_root=getattr(self, "orchestrator_root", None))
                m_roots = [(batches_root / str(t_spec["missions_rel"])).resolve()]
            except (ValueError, FileNotFoundError):
                m_roots = []
        if not m_roots:
            m_roots = list(dict.fromkeys([(batches_root / "docs/missions").resolve(), (self.root_dir / "docs/missions").resolve()]))
        for m_item, s_dir, s_commit, sid, src_file in items:
            m_type = str(m_item.get("om_type") or "").strip() if isinstance(m_item, dict) else ""
            if m_type in _VALID_OM_TYPES:
                found.append(m_type); continue
            matched_type = detect_om_type_in_files([s_dir / "draft.md", s_dir / "prompt_initio.txt"], _OM_MODE_RULES) if s_dir is not None else None
            if matched_type is not None:
                found.append(matched_type); continue
            if s_commit in _COMMIT_OM_MAP:
                found.append(_COMMIT_OM_MAP[s_commit]); continue
            if row_commit in _COMMIT_OM_MAP:
                found.append(_COMMIT_OM_MAP[row_commit]); continue
            src_cands: List[Path] = []
            if src_file:
                sf_p = Path(src_file)
                src_cands.extend([sf_p] if sf_p.is_absolute() else [batches_root / sf_p, self.root_dir / sf_p])
            if sid:
                sid3 = f"{int(sid):03d}" if sid.isdigit() else sid
                for mr in m_roots:
                    if mr.is_dir():
                        src_cands.extend(sorted(mr.glob(f"{sid3}_*.md")))
                        if sid != sid3:
                            src_cands.extend(sorted(mr.glob(f"{sid}_*.md")))
            found.append(detect_om_type_in_files(src_cands, _OM_MODE_RULES) or "om-write")
        return ",".join(dict.fromkeys(found)) if found else _COMMIT_OM_MAP.get(row_commit, "om-write")

    def export_batch_reports(self: Any, lot_query: Optional[str] = None, output_path: Optional[str] = None) -> Dict[str, Any]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        rows = sorted(self.read_queue_rows(ensure_exists=True), key=queue_sort_key)
        rank_by_id, active_pid, queued_cnt = {str(r["batch_id"]): i for i, r in enumerate(rows, start=1)}, self.get_active_worker_pid(), sum(1 for r in rows if r["status"] == "QUEUED")
        if lot_query and lot_query.strip():
            selected_rows = sorted(self.resolve_batch_targets(lot_query, rows=rows), key=queue_sort_key)
            lot_tags = "_".join(f"{int(r['lot'])}.{int(r.get('lot_minor') or 0)}" for r in selected_rows)
            default_fname = f"batch_reports_lots_{lot_tags}.txt"
        else:
            finished = [r for r in rows if r["status"] in _FINISHED_STATUSES]
            selected_rows, default_fname = ([finished[-1]] if finished else ([rows[-1]] if rows else [])), "batch_reports_last_1.txt"
        lines: List[str] = [format_worker_status_header(active_pid, queued_cnt)]
        if selected_rows:
            q_table: List[Tuple[str, ...]] = [
                format_queue_status_row(
                    rank_by_id[str(r["batch_id"])], r, infer_batch_target(r, batch_dir=bdir, default_target=DEFAULT_TARGET_NAME),
                    self.resolve_om_type(bdir, row=r), self.summarize_batch_telemetry(bdir), self.summarize_batch_kv_telemetry(bdir),
                )
                for r in selected_rows for bdir in (self.resolve_batch_dir(r),)
            ]
            lines.append(format_ascii_table(QUEUE_STATUS_HEADERS, q_table))
        else:
            lines.append("⚪ [BATCH STATUS] No batch found in data/batches/.")
        lot_payloads: List[Tuple[Dict[str, Any], Path, List[Dict[str, Any]], Dict[str, str]]] = []
        for q_row in selected_rows:
            batch_id, batch_dir = str(q_row["batch_id"]), self.resolve_batch_dir(q_row)
            step_rows, step_dir_by_seq = self._load_lot_step_rows(batch_dir, q_row)
            lot_payloads.append((q_row, batch_dir, step_rows, step_dir_by_seq))
            if step_rows:
                s_table: List[Tuple[str, ...]] = [
                    format_detail_status_row(sr, self.resolve_om_type(batch_dir, row=q_row, step_row=sr), self.summarize_batch_telemetry(batch_dir, step_row=sr), self.summarize_batch_kv_telemetry(batch_dir, step_row=sr))
                    for sr in step_rows
                ]
                lines.extend([f"📋 [BATCH DETAIL] {batch_id}", format_ascii_table(DETAIL_STATUS_HEADERS, s_table)])
                if (kv_summary := self.summarize_batch_kv_telemetry(batch_dir, detail=True)):
                    lines.append(kv_summary)
            else:
                lines.append(f"📋 [BATCH DETAIL] {batch_id} (STATUS: {q_row['status']} — no batch_state.parquet)")
        missions_total, reports_found, reports_missing = 0, 0, 0
        for q_row, batch_dir, step_rows, step_dir_by_seq in lot_payloads:
            lot_label, batch_id = f"lot{int(q_row['lot'])}.{int(q_row.get('lot_minor') or 0)}", str(q_row["batch_id"])
            if not step_rows:
                missions_total += 1; lot_status, dur_m = str(q_row["status"]), round(float(q_row["duration_s"]) / 60.0, 2)
                root_rep = next((txt for fn in ("final_report.md", "dequeue_error.md") if (rp := batch_dir / fn).is_file() and rp.stat().st_size > 0 and (txt := rp.read_text(encoding="utf-8", errors="replace").strip())), None)
                lines.extend(["", _BANNER_LINE, f"[LOT: {lot_label} | {batch_id}]", f"STATUS: {lot_status} | DURATION: {dur_m:.2f}m | COMMIT: N/A | EXIT: {int(q_row['exit_code'])}", _BANNER_LINE, root_rep if root_rep is not None else f"[RAPPORT INDISPONIBLE — STATUS: {lot_status}]"])
                if root_rep is not None: reports_found += 1
                else: reports_missing += 1
                continue
            for step_row in step_rows:
                missions_total += 1; seq, source_id, slug, step_status = str(step_row["seq"]), str(step_row["source_id"]), str(step_row["slug"]), str(step_row["status"])
                commit_sha, dur_m = str(step_row["commit_sha"]).strip() or "N/A", round(float(step_row["duration_s"]) / 60.0, 2)
                report_text, _ = self._resolve_step_report_text(batch_dir, step_row, step_dir_by_seq)
                lines.extend(["", _BANNER_LINE, f"[LOT: {lot_label} | {batch_id}] | [SEQ {seq} | OM {source_id} | {slug}]", f"STATUS: {step_status} | DURATION: {dur_m:.2f}m | COMMIT: {commit_sha} | EXIT: {int(step_row['exit_code'])}", _BANNER_LINE])
                if report_text is not None:
                    reports_found += 1; lines.append(report_text)
                else:
                    reports_missing += 1; lines.append(f"[RAPPORT INDISPONIBLE — STATUS: {step_status}]")
        cand_out = Path(output_path.strip()) if (output_path and output_path.strip()) else None
        out_file = (cand_out if cand_out.is_absolute() else batches_root / cand_out) if cand_out is not None else (batches_root / "tmp" / default_fname)
        atomic_write_text(out_file, "\n".join(lines) + "\n", rule_tag="[ORCH-BATCH-01]")
        try: display_path = out_file.resolve().relative_to(batches_root.resolve()).as_posix()
        except ValueError: display_path = out_file.as_posix()
        return {"lot_query": lot_query or "", "lots_count": len(selected_rows), "missions_total": missions_total, "reports_found": reports_found, "reports_missing": reports_missing, "output_path": display_path, "output_file": out_file}
