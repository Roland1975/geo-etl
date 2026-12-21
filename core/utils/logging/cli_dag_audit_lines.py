# core/utils/logging/cli_dag_audit_lines.py

import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb

from core.engine import get_duckdb_connection
from core.utils.logging.cli_log_formatters import (
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    COLOR_YELLOW,
    ExecutionCompactFilter,
    StripANSIFormatter,
)
from core.utils.logging.parquet_telemetry_sink import ParquetRunEventHandler
from core.utils.stats.stats_ascii_formatter import format_ascii_table

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_BRACKET_STAGE_RE = re.compile(r"\[([^\]]+)\]")


def setup_run_logger(run_dir: Path) -> None:
    """[GLOBAL-ARC-46] Initializes real-time compact execution_<run_id>.txt and Parquet telemetry handlers."""
    from core.telemetry_docker import init_telemetry_db

    run_dir.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for h in list(root_logger.handlers):
        if isinstance(h, (logging.FileHandler, ParquetRunEventHandler)):
            root_logger.removeHandler(h)
            h.close()
    init_telemetry_db(run_dir)
    fh = logging.FileHandler(
        str(run_dir / f"execution_{run_dir.name}.txt"), mode="w", encoding="utf-8"
    )
    fh.setFormatter(StripANSIFormatter())
    fh.addFilter(ExecutionCompactFilter())
    root_logger.addHandler(fh)
    ev_handler = ParquetRunEventHandler(level=logging.INFO)
    root_logger.addHandler(ev_handler)


def format_dag_routing_lines(
    config: Dict[str, Any], colorize: bool = False, dag_name: Optional[str] = None
) -> List[str]:
    from core.utils.dag.dag_registry import get_dag_spec
    from core.utils.dag.dag_run_paths import infer_run_dag, resolve_run_dir
    from core.utils.dag.dag_stage_paths import get_stage_run_dir

    lines: List[str] = []
    exec_order = get_dag_spec(config, dag_name)["execution_order"]
    if not isinstance(exec_order, list):
        return lines
    for pos, entry in enumerate(exec_order):
        idx, dag_id = (
            (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
        )
        if f"{dag_id}.enabled" not in config:
            continue
        act = bool(config[f"{dag_id}.enabled"])
        st = (
            (f"{COLOR_GREEN}ACTIVE{COLOR_RESET}" if act else f"{COLOR_RED}INACTIVE{COLOR_RESET}")
            if colorize
            else ("ACTIVE" if act else "INACTIVE")
        )
        lines.append(f"[{idx:02d}] [{dag_id.upper()}] {st}")
        if not act:
            continue
        for dep in config[f"{dag_id}.depends_on"]:
            if bool(config[f"{dag_id}.load_{dep}_current_run"]):
                cur_lbl = f"{COLOR_GREEN}CURRENT RUN{COLOR_RESET}" if colorize else "CURRENT RUN"
                lines.append(f"   -> {dep}: {cur_lbl}")
            else:
                r_id = f"{dag_id}.fallback_{dep}_run_id"
                l_fb = f"{dag_id}.fallback_{dep}_dir"
                u_fb = f"{dep}.fallback_dir"
                if r_id in config and str(config[r_id]).strip():
                    raw_id = str(config[r_id]).strip()
                    if Path(raw_id).exists():
                        fb_dir = raw_id
                    else:
                        base_r = Path(str(config["global.output_base_dir"]).strip().strip('"').strip("'"))
                        resolved_run = base_r / raw_id
                        if "dags.registry" in config:
                            try:
                                resolved_run = resolve_run_dir(config, run_override=raw_id, runs_base_dir=base_r, dag_name=dag_name)
                            except FileNotFoundError:
                                fb_dag = infer_run_dag(config, raw_id)
                                resolved_run = (base_r / fb_dag / Path(raw_id).name) if fb_dag else (base_r / raw_id)
                        cand_p = get_stage_run_dir(config, resolved_run, dep, dag_name=dag_name)
                        fb_dir = (cand_p if cand_p.exists() else (resolved_run / dep)).as_posix()
                elif l_fb in config or u_fb in config:
                    fb_p = Path(str(config[l_fb] if l_fb in config else config[u_fb]).strip().strip('"').strip("'"))
                    if not fb_p.exists() and "dags.registry" in config:
                        inferred_dag = infer_run_dag(config, fb_p.parent.name)
                        if inferred_dag is not None:
                            try:
                                mig_run = resolve_run_dir(config, run_override=fb_p.parent.name, runs_base_dir=fb_p.parent.parent, dag_name=inferred_dag)
                                if (mig_run / fb_p.name).exists():
                                    fb_p = mig_run / fb_p.name
                            except FileNotFoundError:
                                pass
                    fb_dir = fb_p.as_posix()
                else:
                    raise KeyError(f"[REG-GEN-SRC-01] Missing fallback directory key: {l_fb} or {u_fb}")
                ok = Path(fb_dir).exists() and Path(fb_dir).is_dir() and any(Path(fb_dir).iterdir())
                d_st = (
                    (f"{COLOR_GREEN}[✅ OK]{COLOR_RESET}" if ok else f"{COLOR_RED}[❌ MISSING/EMPTY]{COLOR_RESET}")
                    if colorize
                    else ("[✅ OK]" if ok else "[❌ MISSING/EMPTY]")
                )
                fb_lbl = f"{COLOR_YELLOW}FALLBACK{COLOR_RESET}" if colorize else "FALLBACK"
                lines.append(f"   -> {dep}: {fb_lbl} ({fb_dir}) {d_st}")
    return lines


def _collect_execution_summary_data(
    run_dir: Path, config: Dict[str, Any], dag_name: Optional[str] = None
) -> Dict[str, Any]:
    """[GLOBAL-ARC-46] Collects per-stage 3-container RAM, spill, O(1) Parquet row counts, and warnings/errors."""
    from core.utils.dag.dag_registry import get_dag_spec
    from core.utils.dag.dag_stage_paths import get_stage_dir_name

    dag_spec = get_dag_spec(config, dag_name)
    active_dag, exec_order = str(dag_spec["name"]), dag_spec["execution_order"]
    tele_map: Dict[str, Tuple[float, float, float, float, float, float, float, bool, bool]] = {}
    warnings_errors: List[Tuple[str, str, str, str]] = []
    done_stages: Set[str] = set()
    started_stages: Set[str] = set()
    peak_3c_mb = 0.0
    stage_rows_typed: List[Dict[str, Any]] = []

    conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="execution_summary_txt")
    try:
        hb_path = run_dir / "logs" / "telemetry_heartbeats.parquet"
        if hb_path.is_file():
            hb_sql = hb_path.as_posix().replace("'", "''")
            hb_cols = {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{hb_sql}')").fetchall()}
            ddb_expr = "ROUND(MAX(COALESCE(duckdb_spill_mb, 0.0)), 2)" if "duckdb_spill_mb" in hb_cols else "0.0"
            app_expr = "ROUND(MAX(COALESCE(app_chunks_mb, 0.0)), 2)" if "app_chunks_mb" in hb_cols else "0.0"
            q_hb = (
                "SELECT stage_id, ROUND(MAX(elapsed_s), 2), ROUND(MAX(COALESCE(etl_ram_mb, 0.0)), 1), "
                "ROUND(MAX(COALESCE(valhalla1_ram_mb, 0.0)), 1), ROUND(MAX(COALESCE(valhalla2_ram_mb, 0.0)), 1), "
                f"ROUND(MAX(COALESCE(temp_spill_mb, 0.0)), 2), {ddb_expr}, {app_expr}, BOOL_OR(sub_step = 'STAGE_END'), "
                f"BOOL_OR(sub_step = 'STAGE_START') FROM read_parquet('{hb_sql}') "
                "WHERE stage_id IS NOT NULL AND stage_id <> '' AND stage_id <> 'GLOBAL' GROUP BY stage_id"
            )
            for row in conn.execute(q_hb).fetchall():
                tele_map[str(row[0])] = (float(row[1] or 0.0), float(row[2] or 0.0), float(row[3] or 0.0), float(row[4] or 0.0), float(row[5] or 0.0), float(row[6] or 0.0), float(row[7] or 0.0), bool(row[8]), bool(row[9]))
            r_3c = conn.execute(
                "SELECT COALESCE(MAX(COALESCE(etl_ram_mb, 0.0) + COALESCE(valhalla1_ram_mb, 0.0) "
                f"+ COALESCE(valhalla2_ram_mb, 0.0)), 0.0) FROM read_parquet('{hb_sql}')"
            ).fetchone()
            peak_3c_mb = float(r_3c[0]) if r_3c and r_3c[0] is not None else 0.0

        ev_path = run_dir / "logs" / "telemetry_events.parquet"
        if ev_path.is_file():
            ev_sql = ev_path.as_posix().replace("'", "''")
            q_ev = (
                "SELECT COALESCE(level, 'INFO'), COALESCE(stage_id, 'GLOBAL'), COALESCE(logger_name, ''), "
                f"COALESCE(message, '') FROM read_parquet('{ev_sql}') "
                "WHERE level IN ('WARNING', 'ERROR', 'CRITICAL') ORDER BY id ASC"
            )
            for lvl, sid, lname, raw_msg in conn.execute(q_ev).fetchall():
                clean = _ANSI_RE.sub("", str(raw_msg))
                warnings_errors.append((str(lvl), str(sid or "GLOBAL"), str(lname), " | ".join(p.strip() for p in clean.splitlines() if p.strip())))
            q_life = f"SELECT COALESCE(stage_id, ''), COALESCE(message, '') FROM read_parquet('{ev_sql}') WHERE message LIKE '✅ [%' OR message LIKE '▶ [%'"
            for sid, raw_msg in conn.execute(q_life).fetchall():
                clean = _ANSI_RE.sub("", str(raw_msg)).strip()
                m_stg = _BRACKET_STAGE_RE.search(clean)
                parsed_id = re.sub(r"^\d+_", "", m_stg.group(1)) if m_stg else ""
                target_set = done_stages if clean.startswith("✅ [") else started_stages
                if sid and sid != "GLOBAL":
                    target_set.add(str(sid))
                if parsed_id:
                    target_set.add(parsed_id)

        if isinstance(exec_order, list):
            for pos, entry in enumerate(exec_order):
                idx, dag_id = (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
                stg_dir: Optional[Path] = run_dir / get_stage_dir_name(config, dag_id, dag_name=active_dag)
                if stg_dir is not None and not stg_dir.is_dir():
                    stg_dir = next((p for p in sorted(run_dir.glob(f"*_{dag_id}")) if p.is_dir()), None)
                out_rows = 0
                if stg_dir is not None and stg_dir.is_dir():
                    for pq_f in sorted(stg_dir.glob("*.parquet")):
                        pq_sql = pq_f.as_posix().replace("'", "''")
                        try:
                            m_row = conn.execute(f"SELECT COALESCE(num_rows, 0) FROM parquet_file_metadata('{pq_sql}')").fetchone()
                            out_rows += int(m_row[0]) if m_row and m_row[0] is not None else 0
                        except duckdb.Error:
                            out_rows += 0
                dur_s, etl_mb, v1_mb, v2_mb, spill_mb, ddb_spill_mb, app_chunks_mb, has_end, has_start = tele_map[dag_id] if dag_id in tele_map else (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, False)
                enabled = (f"{dag_id}.enabled" in config) and bool(config[f"{dag_id}.enabled"])
                st = "SKIPPED" if not enabled else ("OK" if (has_end or dag_id in done_stages) else ("FAILED" if (has_start or dag_id in started_stages or dag_id in tele_map) else "NOT RUN"))
                stage_rows_typed.append({"idx": idx, "dag_id": dag_id, "status": st, "dur_s": dur_s, "rows": out_rows, "etl_mb": etl_mb, "v1_mb": v1_mb, "v2_mb": v2_mb, "spill_mb": spill_mb, "ddb_spill_mb": ddb_spill_mb, "app_chunks_mb": app_chunks_mb})
    finally:
        conn.close()

    return {
        "dag_name": active_dag, "stage_rows": stage_rows_typed,
        "peak_etl_mb": max((float(r["etl_mb"]) for r in stage_rows_typed), default=0.0),
        "peak_v1_mb": max((float(r["v1_mb"]) for r in stage_rows_typed), default=0.0),
        "peak_v2_mb": max((float(r["v2_mb"]) for r in stage_rows_typed), default=0.0),
        "peak_3c_mb": peak_3c_mb,
        "peak_spill_mb": max((float(r["spill_mb"]) for r in stage_rows_typed), default=0.0),
        "peak_ddb_spill_mb": max((float(r["ddb_spill_mb"]) for r in stage_rows_typed), default=0.0),
        "peak_app_chunks_mb": max((float(r["app_chunks_mb"]) for r in stage_rows_typed), default=0.0),
        "total_rows": sum(int(r["rows"]) for r in stage_rows_typed),
        "sum_stage_dur_s": sum(float(r["dur_s"]) for r in stage_rows_typed),
        "warnings_errors": warnings_errors,
    }


def write_execution_summary_txt(
    run_dir: Path, config: Dict[str, Any], status: str, wall_duration_s: float,
    dag_name: Optional[str] = None, error_reason: Optional[str] = None,
) -> Path:
    """[GLOBAL-ARC-46] Atomically rewrites execution_<run_id>.txt with 11-column 3-container ASCII table and final box."""
    data = _collect_execution_summary_data(run_dir, config, dag_name=dag_name)
    wall_s = max(0.0, float(wall_duration_s))
    hms = f"{int(wall_s) // 3600:02d}:{(int(wall_s) % 3600) // 60:02d}:{int(wall_s) % 60:02d}"
    clean_err = " | ".join(p.strip() for p in _ANSI_RE.sub("", str(error_reason or "")).splitlines() if p.strip())

    headers = ("Stage", "Name", "Status", "Dur (s)", "Rows", "RAM geo-etl (MB)", "RAM valhalla (MB)", "RAM valhalla-2 (MB)", "Spill (MB)", "DuckDB Spill (MB)", "App Chunks (MB)")
    rows_fmt: List[Tuple[str, ...]] = []
    counts = {"OK": 0, "FAILED": 0, "SKIPPED": 0, "NOT RUN": 0}
    for r in data["stage_rows"]:
        st = str(r["status"])
        counts[st if st in counts else "NOT RUN"] += 1
        rows_fmt.append(
            (f"{int(r['idx']):02d}", str(r["dag_id"]), st, "-", "-", "-", "-", "-", "-", "-", "-")
            if st in ("SKIPPED", "NOT RUN")
            else (f"{int(r['idx']):02d}", str(r["dag_id"]), st, f"{float(r['dur_s']):.2f}", f"{int(r['rows']):,}", f"{float(r['etl_mb']):.1f}", f"{float(r['v1_mb']):.1f}", f"{float(r['v2_mb']):.1f}", f"{float(r['spill_mb']):.2f}", f"{float(r['ddb_spill_mb']):.2f}", f"{float(r['app_chunks_mb']):.2f}")
        )
    rows_fmt.append(("--", "PEAK / TOTAL", status, f"{float(data['sum_stage_dur_s']):.2f}", f"{int(data['total_rows']):,}", f"{float(data['peak_etl_mb']):.1f}", f"{float(data['peak_v1_mb']):.1f}", f"{float(data['peak_v2_mb']):.1f}", f"{float(data['peak_spill_mb']):.2f}", f"{float(data['peak_ddb_spill_mb']):.2f}", f"{float(data['peak_app_chunks_mb']):.2f}"))
    tbl_lines = format_ascii_table(headers, rows_fmt).splitlines()
    tbl_lines.insert(-2, tbl_lines[0])

    lines: List[str] = [
        "=" * 80, "GEO ETL EXECUTION SUMMARY", "=" * 80,
        f"RUN_ID              : {run_dir.name}", f"DAG                 : {data['dag_name']}",
        f"STATUS              : {status}", f"TOTAL WALL DURATION : {wall_s:.2f} s ({hms})", "", *tbl_lines, "",
    ]
    warn_errs: List[Tuple[str, str, str, str]] = list(data["warnings_errors"])
    if warn_errs or clean_err:
        lines.extend(["WARNINGS & ERRORS", "-" * 80])
        lines.extend(f"- [{lvl}] [{sid}] ({lname}) {msg}" for lvl, sid, lname, msg in warn_errs)
        if clean_err and not any(clean_err in msg for _, _, _, msg in warn_errs):
            lines.append(f"- [ERROR] [GLOBAL] (main) {clean_err}")
        lines.append("")

    box_border = "+" + "=" * 78 + "+"
    box_body = [
        f"GLOBAL STATUS          : {status}",
        f"TOTAL WALL DURATION    : {wall_s:.2f} s ({hms})",
        f"STAGES EXECUTED        : {counts['OK']} OK / {counts['FAILED']} FAILED / {counts['SKIPPED']} SKIPPED / {counts['NOT RUN']} NOT RUN",
        f"TOTAL OUTPUT ROWS      : {int(data['total_rows']):,}",
        f"PEAK RAM geo-etl       : {float(data['peak_etl_mb']):.1f} MB",
        f"PEAK RAM valhalla      : {float(data['peak_v1_mb']):.1f} MB",
        f"PEAK RAM valhalla-2    : {float(data['peak_v2_mb']):.1f} MB",
        f"PEAK 3-CONTAINER RAM   : {float(data['peak_3c_mb']):.1f} MB",
        f"PEAK TEMP SPILL        : {float(data['peak_spill_mb']):.2f} MB",
        f"  - DuckDB Spill       : {float(data['peak_ddb_spill_mb']):.2f} MB",
        f"  - App Chunks         : {float(data['peak_app_chunks_mb']):.2f} MB",
    ] + ([f"ERROR REASON           : {clean_err}"] if clean_err else [])
    lines.extend([box_border, f"| {'FINAL EXECUTION SUMMARY':<76} |", box_border, *(f"| {e:<76} |" for e in box_body), box_border])

    out_path = run_dir / f"execution_{run_dir.name}.txt"
    out_resolved = out_path.resolve()
    root_logger = logging.getLogger()
    for h in list(root_logger.handlers):
        if isinstance(h, logging.FileHandler) and Path(h.baseFilename).resolve() == out_resolved:
            root_logger.removeHandler(h)
            h.close()

    tmp_path = run_dir / f".execution_{run_dir.name}.txt.tmp.{os.getpid()}"
    try:
        tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp_path, out_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed to write execution summary {out_path}: {exc}") from exc
    return out_path
