# tools/mixins/live_status/mixin_ascii_renderer.py
"""[TOOL-DEVEX-09], [TOOL-DEVEX-16], [GLOBAL-ARC-31] & [GLOBAL-ARC-46] Multi-table ASCII renderer with vertical plan."""

from typing import Any, List, Mapping, Tuple

from tools.base_tool import format_ascii_table
from tools.mixins.live_status.mixin_eta_and_renderer import EtaAndRendererMixin

MAX_ASCII_LINES: int = 48
MAX_ASCII_BYTES: int = 6144


class AsciiRendererMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-31] Renders read-only SUMMARY / vertical PLAN / ACTIVE ASCII tables (<=48L / 6KB)."""

    @staticmethod
    def _build_summary_rows(payload: Mapping[str, Any]) -> List[Tuple[str, str]]:
        """Builds (FIELD, VALUE) rows for the SUMMARY table, keeping CMD uncut on a single line."""
        batch, etl, prog = payload["batch"], payload["etl"], payload["progress"]
        if not batch.get("found") and etl is None:
            return [
                ("LOT", "IDLE (no active batch or ETL capsule detected)"),
                ("DAG", "none"),
                ("GLOBAL", "0.0% | ETA n/a"),
                ("CMD", "-"),
            ]
        step = (batch.get("active_step") or {}) if batch.get("found") else {}
        st_lbl = prog["badge"] or str(step.get("status") or batch.get("queue_status") or "UNKNOWN")
        if batch.get("found"):
            lot_val = (
                f"{batch['build_id']} | {str(step.get('slug') or batch.get('batch_id') or '')} | "
                f"{batch['mode']} | {st_lbl} | Q={batch['queued_count']}"
            )
        else:
            lot_val = f"STANDALONE ETL | run={etl['run_id']}"

        if etl is not None:
            m_tag = f" [{etl['infra_cache_mode']}]" if etl.get("infra_cache_mode") else ""
            dag_base = f"{etl['dag_name']}{m_tag}"
            dag_val = f"{dag_base} | {etl['run_id']}" if batch.get("found") else dag_base
        else:
            dag_val = "none (batch)"

        el_s = float(etl["run_elapsed_s"]) if etl is not None else float(batch.get("duration_s") or 0.0)
        ex_b = f" | passes={batch['passes']} tok={batch['est_tok']}" if batch.get("found") else ""
        glob_val = (
            f"{prog['pct']:.1f}% | elapsed={EtaAndRendererMixin.format_duration_compact(el_s)} | "
            f"ETA {prog['eta_label']}{ex_b}"
        )
        cmd_val = str(payload.get("make_command") or "").strip() or "-"
        return [("LOT", lot_val), ("DAG", dag_val), ("GLOBAL", glob_val), ("CMD", cmd_val)]

    @staticmethod
    def _build_plan_rows(payload: Mapping[str, Any]) -> List[Tuple[str, str, str, str, str]]:
        """Builds full vertical PLAN rows (#, SCOPE, STAGE / PHASE, STATUS, ELAPSED) with zero nominal truncation."""
        etl, prog = payload["etl"], payload["progress"]
        plan_items = list(prog.get("plan_items") or [])
        sub_items = list(prog.get("sub_plan_items") or [])
        rows: List[Tuple[str, str, str, str, str]] = []

        if etl is None:
            for i, it in enumerate(plan_items, start=1):
                rows.append((str(i), "batch", str(it["name"]), str(it["status"]), "-"))
        else:
            dag_name = str(etl["dag_name"])
            stage_indices = etl.get("stage_indices") or {}
            stage_max_elapsed = etl.get("stage_max_elapsed") or {}
            if sub_items and sub_items != plan_items:
                for i, it in enumerate(plan_items, start=1):
                    st = str(it["status"])
                    el_txt = (
                        EtaAndRendererMixin.format_duration_compact(float(etl["run_elapsed_s"]))
                        if st == "RUN"
                        else "-"
                    )
                    rows.append((f"M{i}", "e2e", str(it["name"]), st, el_txt))
                for j, it in enumerate(sub_items, start=1):
                    sid = str(it["name"])
                    el_v = float(stage_max_elapsed.get(sid) or 0.0)
                    el_txt = EtaAndRendererMixin.format_duration_compact(el_v) if el_v > 0.0 else "-"
                    rows.append((str(stage_indices.get(sid, j)), dag_name, sid, str(it["status"]), el_txt))
            else:
                for i, it in enumerate(plan_items, start=1):
                    sid = str(it["name"])
                    el_v = float(stage_max_elapsed.get(sid) or 0.0)
                    el_txt = EtaAndRendererMixin.format_duration_compact(el_v) if el_v > 0.0 else "-"
                    rows.append((str(stage_indices.get(sid, i)), dag_name, sid, str(it["status"]), el_txt))

        return rows or [("-", "-", "-", "-", "-")]

    @staticmethod
    def _build_active_rows(payload: Mapping[str, Any]) -> List[Tuple[str, str, str, str, str]]:
        """Builds ACTIVE table row (TARGET, PROGRESS / SUB-STEP, RAM3C, SPILL (DDB/CHK), HB)."""
        batch, etl = payload["batch"], payload["etl"]
        if etl is not None:
            m_tag = f" [{etl['infra_cache_mode']}]" if etl.get("infra_cache_mode") else ""
            target = f"{etl['dag_name']}.{etl['active_stage']}{m_tag}"
            if int(etl.get("progress_total") or 0) > 0:
                p_seg = f"{etl['progress_done']}/{etl['progress_total']} ({etl['rate_req_s']:.1f}/s)"
            elif etl.get("stage_progress_frac") is not None:
                p_seg = f"{etl.get('sub_step') or '-'} ({float(etl['stage_progress_frac']) * 100.0:.1f}%)"
            else:
                p_seg = str(etl.get("sub_step") or "") or "-"
            ram3c = f"{etl['ram_3c_mb']:.0f}MB{' SHM' if etl.get('shm_fresh') else ''}"
            ddb_sp = float(etl.get("duckdb_spill_mb") or 0.0)
            app_chk = float(etl.get("app_chunks_mb") or 0.0)
            spill = f"{etl['spill_mb']:.0f}MB (ddb={ddb_sp:.0f}/chk={app_chk:.0f})"
            hb = f"{etl['hb_age_s']:.0f}s" if etl.get("hb_age_s") is not None else "n/a"
            return [(target, p_seg, ram3c, spill, hb)]

        step = (batch.get("active_step") or {}) if batch.get("found") else {}
        hb = f"{batch['log_hb_age_s']:.0f}s" if batch.get("log_hb_age_s") is not None else "n/a"
        return [(f"step={str(step.get('seq') or '01')}", f"pid_alive={batch.get('batch_pid_alive')}", "-", "-", hb)]

    @staticmethod
    def render_ascii_status(payload: Mapping[str, Any]) -> str:
        """Renders IDLE SUMMARY or active SUMMARY / PLAN / ACTIVE ASCII tables within <=48 lines & <=6144 bytes."""
        batch, etl = payload["batch"], payload["etl"]
        summary_rows: List[Tuple[str, ...]] = list(AsciiRendererMixin._build_summary_rows(payload))
        summary_tbl = "SUMMARY\n" + format_ascii_table(("FIELD", "VALUE"), summary_rows)
        if not batch.get("found") and etl is None:
            return summary_tbl + "\n"

        plan_rows: List[Tuple[str, ...]] = list(AsciiRendererMixin._build_plan_rows(payload))
        active_rows: List[Tuple[str, ...]] = list(AsciiRendererMixin._build_active_rows(payload))
        plan_hdr = ("#", "SCOPE", "STAGE / PHASE", "STATUS", "ELAPSED")
        active_hdr = ("TARGET", "PROGRESS / SUB-STEP", "RAM3C", "SPILL (DDB/CHK)", "HB")
        active_tbl = "ACTIVE\n" + format_ascii_table(active_hdr, active_rows)

        plan_tbl = "PLAN\n" + format_ascii_table(plan_hdr, plan_rows)
        out = f"{summary_tbl}\n\n{plan_tbl}\n\n{active_tbl}\n"
        while (len(out.splitlines()) > MAX_ASCII_LINES or len(out.encode("utf-8")) > MAX_ASCII_BYTES) and len(plan_rows) > 1:
            plan_rows.pop()
            trimmed: List[Tuple[str, ...]] = plan_rows[:-1] + [("...", "...", "...", "...", "...")] if len(plan_rows) > 1 else plan_rows
            plan_tbl = "PLAN\n" + format_ascii_table(plan_hdr, trimmed)
            out = f"{summary_tbl}\n\n{plan_tbl}\n\n{active_tbl}\n"
        return out
