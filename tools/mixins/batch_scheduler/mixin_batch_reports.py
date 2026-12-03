# tools/mixins/batch_scheduler/mixin_batch_reports.py
"""[TOOL-DEVEX-04] [TOOL-DEVEX-07] & [GLOBAL-ARC-31] Batch final reports aggregator and deterministic text exporter mixin."""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq
import yaml

from core.utils.utils_stats import format_ascii_table

_BANNER_LINE = "=" * 80
_FINISHED_STATUSES = ("DONE", "FAILED", "ABORTED", "ARCHIVED")


class BatchReportsMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal mixin exporting batch-status, batch details & final reports."""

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

    def export_batch_reports(
        self: Any,
        lot_query: Optional[str] = None,
        output_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        rank_key: Any = lambda r: (float(r["queue_rank"]), int(r["lot"]), int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r["batch_id"]))
        rows = sorted(self.read_queue_rows(ensure_exists=True), key=rank_key)
        rank_by_id = {str(r["batch_id"]): i for i, r in enumerate(rows, start=1)}
        active_pid = self.get_active_worker_pid()
        queued_cnt = sum(1 for r in rows if r["status"] == "QUEUED")
        if lot_query and lot_query.strip():
            selected_rows = sorted(self.resolve_batch_targets(lot_query, rows=rows), key=rank_key)
            lot_tags = "_".join(f"{int(r['lot'])}.{int(r.get('lot_minor') or 0)}" for r in selected_rows)
            default_fname = f"batch_reports_lots_{lot_tags}.txt"
        else:
            finished = [r for r in rows if r["status"] in _FINISHED_STATUSES]
            selected_rows = [finished[-1]] if finished else ([rows[-1]] if rows else [])
            default_fname = "batch_reports_last_1.txt"

        lines: List[str] = [
            f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)"
            if active_pid is not None
            else f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {len(rows)} lot(s) ({queued_cnt} QUEUED)"
        ]
        if selected_rows:
            q_headers: Tuple[str, ...] = ("RANK", "LOT", "BATCH_ID", "STATUS", "MISSIONS", "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DURATION_M", "EXIT")
            q_table: List[Tuple[str, ...]] = [
                (
                    str(rank_by_id[str(r["batch_id"])]), f"lot{int(r['lot'])}.{int(r.get('lot_minor') or 0)}", str(r["batch_id"]), str(r["status"]), str(r["missions_count"]),
                    str(r["inv_model"]), str(r["run_model"]), str(r["started_at"]),
                    f"{round(float(r['duration_s']) / 60.0, 2):.2f}", str(r["exit_code"]),
                )
                for r in selected_rows
            ]
            lines.append(format_ascii_table(q_headers, q_table))
        else:
            lines.append("⚪ [BATCH STATUS] No batch found in data/batches/ISO_*_lot*.")

        lot_payloads: List[Tuple[Dict[str, Any], Path, List[Dict[str, Any]], Dict[str, str]]] = []
        s_headers: Tuple[str, ...] = ("SEQ", "ID", "SLUG", "STATUS", "STARTED_AT", "ENDED_AT", "DURATION_M", "COMMIT", "EXIT")
        for q_row in selected_rows:
            batch_id = str(q_row["batch_id"])
            batch_dir = self.resolve_batch_dir(q_row)
            step_rows, step_dir_by_seq = self._load_lot_step_rows(batch_dir, q_row)
            lot_payloads.append((q_row, batch_dir, step_rows, step_dir_by_seq))
            if step_rows:
                s_table: List[Tuple[str, ...]] = [
                    (
                        str(sr["seq"]), str(sr["source_id"]), str(sr["slug"]), str(sr["status"]),
                        str(sr["started_at"]), str(sr["ended_at"]), f"{round(float(sr['duration_s']) / 60.0, 2):.2f}",
                        str(sr["commit_sha"]), str(sr["exit_code"]),
                    )
                    for sr in step_rows
                ]
                lines.extend([f"📋 [BATCH DETAIL] {batch_id}", format_ascii_table(s_headers, s_table)])
            else:
                lines.append(f"📋 [BATCH DETAIL] {batch_id} (STATUS: {q_row['status']} — no batch_state.parquet)")

        missions_total, reports_found, reports_missing = 0, 0, 0
        for q_row, batch_dir, step_rows, step_dir_by_seq in lot_payloads:
            lot_label, batch_id = f"lot{int(q_row['lot'])}.{int(q_row.get('lot_minor') or 0)}", str(q_row["batch_id"])
            if not step_rows:
                missions_total += 1
                reports_missing += 1
                lot_status = str(q_row["status"])
                dur_m = round(float(q_row["duration_s"]) / 60.0, 2)
                lines.extend([
                    "", _BANNER_LINE, f"[LOT: {lot_label} | {batch_id}]",
                    f"STATUS: {lot_status} | DURATION: {dur_m:.2f}m | COMMIT: N/A | EXIT: {int(q_row['exit_code'])}",
                    _BANNER_LINE, f"[RAPPORT INDISPONIBLE — STATUS: {lot_status}]",
                ])
                continue
            for step_row in step_rows:
                missions_total += 1
                seq, source_id, slug = str(step_row["seq"]), str(step_row["source_id"]), str(step_row["slug"])
                step_status = str(step_row["status"])
                commit_sha = str(step_row["commit_sha"]).strip() or "N/A"
                dur_m = round(float(step_row["duration_s"]) / 60.0, 2)
                report_text, _ = self._resolve_step_report_text(batch_dir, step_row, step_dir_by_seq)
                lines.extend([
                    "", _BANNER_LINE, f"[LOT: {lot_label} | {batch_id}] | [SEQ {seq} | OM {source_id} | {slug}]",
                    f"STATUS: {step_status} | DURATION: {dur_m:.2f}m | COMMIT: {commit_sha} | EXIT: {int(step_row['exit_code'])}",
                    _BANNER_LINE,
                ])
                if report_text is not None:
                    reports_found += 1
                    lines.append(report_text)
                else:
                    reports_missing += 1
                    lines.append(f"[RAPPORT INDISPONIBLE — STATUS: {step_status}]")

        if output_path and output_path.strip():
            cand_out = Path(output_path.strip())
            out_file = cand_out if cand_out.is_absolute() else self.root_dir / cand_out
        else:
            out_file = self.root_dir / "tmp" / default_fname
        out_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = out_file.parent / f"{out_file.name}.tmp.{os.getpid()}"
        tmp_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp_file, out_file)

        try:
            display_path = out_file.resolve().relative_to(self.root_dir.resolve()).as_posix()
        except ValueError:
            display_path = out_file.as_posix()
        return {
            "lot_query": lot_query or "",
            "lots_count": len(selected_rows),
            "missions_total": missions_total,
            "reports_found": reports_found,
            "reports_missing": reports_missing,
            "output_path": display_path,
            "output_file": out_file,
        }
