# tools/mixins/batch_scheduler/mixin_batch_reports.py
"""[ORCH-BATCH-01] Batch final reports aggregator and deterministic text exporter mixin."""

import os, re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from tools.base_tool import format_ascii_table
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_batch_target_scope import DEFAULT_TARGET_NAME

_BANNER_LINE = "=" * 80
_FINISHED_STATUSES = ("DONE", "FAILED", "ABORTED", "ARCHIVED")
_VALID_OM_TYPES = ("om-plan", "om-read", "om-write")
_OM_MODE_RULES = ((_MODE_WRITE_RE, "om-write"), (_MODE_RO_PLAN_RE, "om-plan"), (_MODE_RO_PURE_RE, "om-read"))
_COMMIT_OM_MAP = {"READ_ONLY_PLAN": "om-plan", "READ_ONLY": "om-read"}
_LAUNCH_TARGET_RE = re.compile(r'\btarget="([^"]+)"')
_OPT1_TARGET_RE = re.compile(r"__([a-z0-9_-]+)__\d{8}[_T]\d{6}$")


class BatchReportsMixin:
    """[ORCH-BATCH-01] Orthogonal mixin exporting batch-status, batch details, and final reports."""

    def _load_lot_step_rows(self: Any, batch_dir: Path, q_row: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        step_dir_by_seq: Dict[str, str] = {}
        plan_missions: List[Dict[str, Any]] = []
        plan_path = batch_dir / "batch_plan.yaml"
        if plan_path.is_file():
            loaded = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("missions"), list):
                for mission_item in loaded["missions"]:
                    if isinstance(mission_item, dict):
                        plan_missions.append(mission_item)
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
                    "seq": str(m["seq"]) if "seq" in m else f"{idx:02d}",
                    "source_id": str(m["source_id"]) if "source_id" in m else "000",
                    "slug": str(m["slug"]) if "slug" in m else "unknown",
                    "status": str(q_row["status"]), "started_at": "", "ended_at": "",
                    "duration_s": 0.0, "commit_sha": "", "exit_code": int(q_row["exit_code"]),
                }
                for idx, m in enumerate(plan_missions, start=1)
            ]
            synth_rows.sort(key=lambda s: (int(str(s["seq"])) if str(s["seq"]).isdigit() else 999, str(s["seq"])))
            return synth_rows, step_dir_by_seq
        return [], {}

    def _resolve_step_report_text(
        self: Any,
        batch_dir: Path,
        step_row: Dict[str, Any],
        step_dir_by_seq: Dict[str, str],
    ) -> Tuple[Optional[str], Optional[Path]]:
        seq, source_id, slug = str(step_row["seq"]), str(step_row["source_id"]), str(step_row["slug"])
        step_name = step_dir_by_seq[seq] if seq in step_dir_by_seq else f"{seq}__{source_id}_{slug}"
        step_dir = batch_dir / step_name
        for fname in ("final_report.md", "audit_report.md"):
            cand = step_dir / fname
            if cand.is_file() and cand.stat().st_size > 0:
                content = cand.read_text(encoding="utf-8", errors="replace").strip()
                if content:
                    return content, cand
        return None, None

    def resolve_om_type(
        self: Any,
        batch_dir: Path,
        row: Optional[Dict[str, Any]] = None,
        step_row: Optional[Dict[str, Any]] = None,
    ) -> str:
        batches_root = getattr(self, "repo_root", self.root_dir)
        plan_doc: Dict[str, Any] = {}
        plan_path = batch_dir / "batch_plan.yaml"
        if plan_path.is_file():
            try:
                loaded = yaml.safe_load(plan_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    plan_doc = loaded
            except (OSError, yaml.YAMLError):
                plan_doc = {}
        plan_missions: List[Dict[str, Any]] = [m for m in plan_doc.get("missions", []) if isinstance(m, dict)] if isinstance(plan_doc.get("missions"), list) else []
        if step_row is None and isinstance(plan_doc.get("om_type"), str):
            toks = [t.strip() for t in str(plan_doc["om_type"]).split(",") if t.strip()]
            if toks and all(t in _VALID_OM_TYPES for t in toks):
                return ",".join(dict.fromkeys(toks))
        row_commit = str((row or {}).get("commit_sha") or "").strip()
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
                items = [(None, None, "", mid, "") for mid in m_ids]
            else:
                return _COMMIT_OM_MAP.get(row_commit, "om-write")
        found: List[str] = []
        t_rel = str(plan_doc.get("target_root_rel") or "").strip()
        m_roots: List[Path] = []
        if t_rel:
            m_roots.append((batches_root / t_rel / "docs/missions").resolve())
        for base_p in (batches_root / "docs/missions", self.root_dir / "docs/missions"):
            res_p = base_p.resolve()
            if res_p not in m_roots:
                m_roots.append(res_p)
        for m_item, s_dir, s_commit, sid, src_file in items:
            m_type = str(m_item.get("om_type") or "").strip() if isinstance(m_item, dict) else ""
            if m_type in _VALID_OM_TYPES:
                found.append(m_type); continue
            matched_type: Optional[str] = None
            if s_dir is not None:
                for fn in ("draft.md", "prompt_initio.txt"):
                    if (cand_p := s_dir / fn).is_file():
                        try: txt = cand_p.read_text(encoding="utf-8", errors="replace")
                        except OSError: txt = ""
                        if (matched_type := next((om_t for rx, om_t in _OM_MODE_RULES if rx.search(txt)), None)) is not None:
                            break
            if matched_type is not None:
                found.append(matched_type); continue
            if s_commit in _COMMIT_OM_MAP:
                found.append(_COMMIT_OM_MAP[s_commit]); continue
            if row_commit in _COMMIT_OM_MAP:
                found.append(_COMMIT_OM_MAP[row_commit]); continue
            src_cands: List[Path] = []
            if src_file:
                sf_p = Path(src_file)
                if sf_p.is_absolute():
                    src_cands.append(sf_p)
                else:
                    src_cands.extend([batches_root / sf_p, self.root_dir / sf_p])
            if sid:
                sid3 = f"{int(sid):03d}" if sid.isdigit() else sid
                for mr in m_roots:
                    if mr.is_dir():
                        src_cands.extend(sorted(mr.glob(f"{sid3}_*.md")))
                        if sid != sid3:
                            src_cands.extend(sorted(mr.glob(f"{sid}_*.md")))
            for sc_p in src_cands:
                if sc_p.is_file():
                    try: txt = sc_p.read_text(encoding="utf-8", errors="replace")
                    except OSError: txt = ""
                    if (matched_type := next((om_t for rx, om_t in _OM_MODE_RULES if rx.search(txt)), None)) is not None:
                        break
            found.append(matched_type or "om-write")
        return ",".join(dict.fromkeys(found)) if found else _COMMIT_OM_MAP.get(row_commit, "om-write")

    def export_batch_reports(self: Any, lot_query: Optional[str] = None, output_path: Optional[str] = None) -> Dict[str, Any]:
        batches_root = getattr(self, "repo_root", self.root_dir)
        rank_key: Any = lambda r: (float(r["queue_rank"]), int(r["lot"]), int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r["batch_id"]))
        rows = sorted(self.read_queue_rows(ensure_exists=True), key=rank_key)
        rank_by_id, active_pid, queued_cnt = {str(r["batch_id"]): i for i, r in enumerate(rows, start=1)}, self.get_active_worker_pid(), sum(1 for r in rows if r["status"] == "QUEUED")
        if lot_query and lot_query.strip():
            selected_rows = sorted(self.resolve_batch_targets(lot_query, rows=rows), key=rank_key)
            lot_tags = "_".join(f"{int(r['lot'])}.{int(r.get('lot_minor') or 0)}" for r in selected_rows)
            default_fname = f"batch_reports_lots_{lot_tags}.txt"
        else:
            finished = [r for r in rows if r["status"] in _FINISHED_STATUSES]
            selected_rows, default_fname = ([finished[-1]] if finished else ([rows[-1]] if rows else [])), "batch_reports_last_1.txt"
        lines: List[str] = [f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {queued_cnt} QUEUED" if active_pid is not None else f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {queued_cnt} QUEUED"]
        if selected_rows:
            q_headers: Tuple[str, ...] = ("RANK", "LOT", "TARGET", "BATCH_ID", "TYPE", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "EXIT")
            q_table: List[Tuple[str, ...]] = []
            for r in selected_rows:
                bdir = self.resolve_batch_dir(r)
                t_val = str(r.get("target") or "").strip()
                if not t_val and (plan_p := bdir / "batch_plan.yaml").is_file():
                    try:
                        pl = yaml.safe_load(plan_p.read_text(encoding="utf-8", errors="replace"))
                        if isinstance(pl, dict): t_val = str(pl.get("target") or "").strip()
                    except (OSError, yaml.YAMLError): pass
                if not t_val and (m_lc := _LAUNCH_TARGET_RE.search(str(r.get("launch_command") or ""))): t_val = m_lc.group(1).strip()
                if not t_val and (m_o1 := _OPT1_TARGET_RE.search(str(r["batch_id"]))): t_val = m_o1.group(1).strip()
                q_table.append((str(rank_by_id[str(r["batch_id"])]), f"lot{int(r['lot'])}.{int(r.get('lot_minor') or 0)}", t_val or DEFAULT_TARGET_NAME, str(r["batch_id"]), self.resolve_om_type(bdir, row=r), str(r["status"]), str(r["missions_count"]), str(r["inv_model"]), str(r["run_model"]), str(r["started_at"]), f"{round(float(r['duration_s']) / 60.0, 2):.2f}", *self.summarize_batch_telemetry(bdir), self.summarize_batch_kv_telemetry(bdir), str(r["exit_code"])))
            lines.append(format_ascii_table(q_headers, q_table))
        else:
            lines.append("⚪ [BATCH STATUS] No batch found in data/batches/.")
        lot_payloads: List[Tuple[Dict[str, Any], Path, List[Dict[str, Any]], Dict[str, str]]] = []
        s_headers: Tuple[str, ...] = ("SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "PASSES", "EST_TOK", "KV%", "COMMIT", "EXIT")
        for q_row in selected_rows:
            batch_id, batch_dir = str(q_row["batch_id"]), self.resolve_batch_dir(q_row)
            step_rows, step_dir_by_seq = self._load_lot_step_rows(batch_dir, q_row)
            lot_payloads.append((q_row, batch_dir, step_rows, step_dir_by_seq))
            if step_rows:
                s_table: List[Tuple[str, ...]] = [(str(sr["seq"]), str(sr["source_id"]), str(sr["slug"]), self.resolve_om_type(batch_dir, row=q_row, step_row=sr), str(sr["status"]), str(sr["started_at"]), str(sr["ended_at"]), f"{round(float(sr['duration_s']) / 60.0, 2):.2f}", *self.summarize_batch_telemetry(batch_dir, step_row=sr), self.summarize_batch_kv_telemetry(batch_dir, step_row=sr), str(sr["commit_sha"]), str(sr["exit_code"])) for sr in step_rows]
                lines.extend([f"📋 [BATCH DETAIL] {batch_id}", format_ascii_table(s_headers, s_table)])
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
        if output_path and output_path.strip():
            cand_out = Path(output_path.strip())
            out_file = cand_out if cand_out.is_absolute() else batches_root / cand_out
        else:
            out_file = batches_root / "tmp" / default_fname
        out_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = out_file.parent / f"{out_file.name}.tmp.{os.getpid()}"
        tmp_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp_file, out_file)
        try:
            display_path = out_file.resolve().relative_to(batches_root.resolve()).as_posix()
        except ValueError:
            display_path = out_file.as_posix()
        return {"lot_query": lot_query or "", "lots_count": len(selected_rows), "missions_total": missions_total, "reports_found": reports_found, "reports_missing": reports_missing, "output_path": display_path, "output_file": out_file}
