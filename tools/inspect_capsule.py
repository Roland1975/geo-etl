# tools/inspect_capsule.py

import argparse
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.utils.logging.docker_cgroup_stats import R1_COMPACT_HEADERS, R1_COMPACT_INDICES, R1_HEADERS, build_heartbeat_r1_query
from core.utils.utils_dag_routing import (
    get_all_dag_stage_ids,
    get_dag_spec,
    resolve_run_dir as resolve_dag_run_dir,
)
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.inspect_capsule import LineageComparatorMixin, PARQUET_DISCOVERY_EXTS, PARQUET_SKIP_PARTS, RELEASE_DIR_RE, ValueSampleComparatorMixin

_ALERT_LINE_RE = re.compile(r"\[WARN|\[FAIL|\[ERROR|\bVIOLATION\b|\bALERT\b|\bDEAD_ZERO_COL=(?!0\b)\d+|\bBOOL_SAT_100PCT=(?!0\b)\d+|❌|⚠️|\|\s*(?:WARN|FAIL|ERROR)\s*\|")
_MULTI_WS_RE = re.compile(r"\s{2,}")
_CAPSULE_REQUIRED_ARTIFACTS = (
    "dag_routing_audit.txt", "yaml/pipeline.yaml", "yaml/specs.yaml", "yaml/parquet_contracts.yaml", "md/README.md",
)


class InspectCapsuleTool(ValueSampleComparatorMixin, LineageComparatorMixin, BaseCLITool):
    """[GLOBAL-ARC-46] & [TOOL-DEVEX-06] Read-only Time Capsule Forensics Inspector and v2 inter-run comparator."""

    def resolve_run_dir(
        self, run_override: Optional[str] = None, runs_base_dir: Path = Path("data/runs"), dag_name: Optional[str] = None
    ) -> Path:
        return resolve_dag_run_dir(
            self.config,
            run_override=run_override,
            runs_base_dir=runs_base_dir,
            dag_name=dag_name,
            root_dir=self.root_dir,
            error_tag="[TOOL-DEVEX-06]",
        )

    def inspect_telemetry_parquets(
        self, run_dir: Path, stage_filter: Optional[str] = None, include_logs: bool = False
    ) -> Tuple[List[Tuple[Any, ...]], List[Tuple[Any, ...]], List[str], List[Tuple[Any, ...]]]:
        hb_path, ev_path = run_dir / "logs" / "telemetry_heartbeats.parquet", run_dir / "logs" / "telemetry_events.parquet"
        if not hb_path.is_file():
            return [], [], [f"[WARN-NO-TELEMETRY-PARQUET] Missing {hb_path.as_posix()}"], []
        hb_str, hb_esc = hb_path.as_posix(), hb_path.as_posix().replace("'", "''")
        conn = get_duckdb_connection(self.config, context_id="inspect_capsule_telemetry")
        try:
            w_stg = "WHERE stage_id = ?" if stage_filter else ""
            q_r1, params, q_tmp_growth = build_heartbeat_r1_query(conn, hb_str, stage_filter=stage_filter)
            r1_rows = conn.execute(q_r1, params).fetchall()
            w_r2 = "WHERE sub_step NOT IN ('STAGE_START', 'STAGE_END')" + (" AND stage_id = ?" if stage_filter else "")
            q_r2 = (
                "SELECT stage_id, sub_step, COUNT(*) AS ticks, ROUND(MAX(elapsed_s), 2) AS sub_elapsed_s, "
                "ROUND(MAX(etl_ram_mb), 1) AS peak_etl_ram_mb, ROUND(AVG(valhalla1_cpu_pct), 1) AS v1_cpu_avg, ROUND(AVG(valhalla2_cpu_pct), 1) AS v2_cpu_avg, "
                "ROUND(ABS(AVG(valhalla1_cpu_pct) - AVG(valhalla2_cpu_pct)) / GREATEST(1.0, AVG(valhalla1_cpu_pct) + AVG(valhalla2_cpu_pct)), 3) AS valhalla_imbalance_ratio, "
                "MAX(progress_done) AS done, MAX(progress_total) AS total, ROUND(AVG(rate_req_s), 2) AS avg_req_s, ROUND(MAX(rate_req_s), 2) AS peak_req_s "
                f"FROM read_parquet('{hb_esc}') {w_r2} GROUP BY stage_id, sub_step ORDER BY MIN(id) ASC"
            )
            r2_rows = conn.execute(q_r2, params).fetchall()
            anomalies: List[str] = []
            for row in r2_rows:
                stg, sub, _, _, _, v1_avg, v2_avg, imb = row[:8]
                v_sum = float(v1_avg or 0.0) + float(v2_avg or 0.0)
                if (str(sub).startswith(("35.2", "36.2")) or "valhalla" in str(stg) or "macro_routes" in str(stg)) and v_sum >= 10.0 and float(imb or 0.0) > 0.25:
                    anomalies.append(f"[WARN-VALHALLA-ASYMMETRY] {stg} / {sub}: valhalla_imbalance_ratio={imb} (v1={v1_avg}%, v2={v2_avg}%)")
            hb_cols = {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{hb_esc}')").fetchall()}
            ddb_expr = "ROUND(COALESCE(duckdb_spill_mb, 0.0), 2)" if "duckdb_spill_mb" in hb_cols else "0.0"
            app_expr = "ROUND(COALESCE(app_chunks_mb, 0.0), 2)" if "app_chunks_mb" in hb_cols else "0.0"
            q_leak = f"SELECT stage_id, temp_spill_files, ROUND(temp_spill_mb, 2), {ddb_expr}, {app_expr} FROM read_parquet('{hb_esc}') WHERE sub_step = 'STAGE_END' AND temp_spill_files > 0" + (" AND stage_id = ?" if stage_filter else "")
            for stg, sp_f, sp_mb, ddb_mb, app_mb in conn.execute(q_leak, params).fetchall():
                anomalies.append(f"[FAIL-TEMP-SPILL-LEAK] [GLOBAL-ARC-23] {stg}: temp_spill_files={sp_f} ({sp_mb} MB; duckdb={ddb_mb} MB, app_chunks={app_mb} MB) on STAGE_END")
            if q_tmp_growth:
                for stg, d_mb, d_f in conn.execute(q_tmp_growth, params).fetchall():
                    anomalies.append(f"[WARN-TMP-DIR-GROWTH] [GLOBAL-ARC-23] {stg}: tmp_dir +{float(d_mb):.2f} MB ({int(d_f):+d} files) on STAGE_END")

            event_rows: List[Tuple[Any, ...]] = []
            if ev_path.is_file():
                ev_str = ev_path.as_posix().replace("'", "''")
                q_ev_warn = f"SELECT level, stage_id, logger_name, message FROM read_parquet('{ev_str}') WHERE level IN ('WARNING', 'ERROR', 'CRITICAL')" + (" AND stage_id = ?" if stage_filter else "") + " ORDER BY id ASC"
                for lvl, stg, l_name, msg in conn.execute(q_ev_warn, params).fetchall():
                    anomalies.append(f"[EVENT-{lvl}] {stg} ({l_name}): {_MULTI_WS_RE.sub(' ', str(msg).strip())}")
                if include_logs:
                    event_rows = conn.execute(f"SELECT id, ROUND(elapsed_s, 2), stage_id, level, logger_name, message FROM read_parquet('{ev_str}') {w_stg} ORDER BY id ASC", params).fetchall()
            return r1_rows, r2_rows, anomalies, event_rows
        finally:
            conn.close()

    def inspect_parquets_and_reports(self, run_dir: Path, stage_filter: Optional[str] = None) -> Tuple[List[Tuple[str, ...]], List[str]]:
        stage_dirs = [d for d in sorted(run_dir.iterdir()) if d.is_dir() and d.name not in PARQUET_SKIP_PARTS and (not stage_filter or stage_filter in d.name or (stage_filter == "release" and bool(RELEASE_DIR_RE.match(d.name))))]
        r4_rows: List[Tuple[str, ...]] = []
        conn = get_duckdb_connection(self.config, context_id="inspect_capsule_pq")
        try:
            for s_dir in stage_dirs:
                pq_files = sorted(pq_f for ext in PARQUET_DISCOVERY_EXTS for pq_f in s_dir.rglob(ext) if pq_f.is_file() and not (PARQUET_SKIP_PARTS & set(pq_f.relative_to(s_dir).parts)))
                if not pq_files:
                    continue
                paths_sql = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in pq_files)
                q_meta = (
                    "SELECT COUNT(DISTINCT file_name), COALESCE(SUM(rg_rows), 0), COUNT(*), ROUND(COALESCE(SUM(rg_bytes), 0) / 1048576.0, 3) FROM ("
                    f"SELECT file_name, row_group_id, MAX(row_group_num_rows) AS rg_rows, SUM(total_compressed_size) AS rg_bytes FROM parquet_metadata([{paths_sql}]) GROUP BY 1, 2)"
                )
                row_m = conn.execute(q_meta).fetchone() or (0, 0, 0, 0.0)
                r4_rows.append((s_dir.name, str(int(row_m[0])), str(int(row_m[1])), str(int(row_m[2])), f"{float(row_m[3]):.3f}"))
        finally:
            conn.close()

        txt_targets: List[Path] = [run_dir / "dag_routing_audit.txt"] if not stage_filter and (run_dir / "dag_routing_audit.txt").is_file() else []
        for s_dir in stage_dirs:
            if (s_dir / "reports").is_dir():
                txt_targets.extend(sorted((s_dir / "reports").glob("*.txt")))
            txt_targets.extend(sorted(s_dir.glob("audit_schema_*.txt")))

        ascii_alerts: List[str] = [
            f"{tf.relative_to(run_dir).as_posix()}: {_MULTI_WS_RE.sub(' ', ln.strip())}"
            for tf in txt_targets if "audit_samples_" not in tf.name
            for ln in tf.read_text(encoding="utf-8", errors="replace").splitlines() if _ALERT_LINE_RE.search(ln)
        ]
        if not stage_filter and (run_dir / "settings.ini").is_file():
            for rel_art in _CAPSULE_REQUIRED_ARTIFACTS:
                if not (run_dir / rel_art).is_file():
                    ascii_alerts.append(f"[WARN-CAPSULE-ARTIFACT-MISSING] [GLOBAL-ARC-4] Missing {rel_art}")
            if not ((run_dir / "csv").is_dir() and any((run_dir / "csv").glob("*_cfg.csv"))):
                ascii_alerts.append("[WARN-CAPSULE-ARTIFACT-MISSING] [GLOBAL-ARC-4] Missing csv/*_cfg.csv")
        return r4_rows, ascii_alerts

    def execute(
        self, run_override: Optional[str] = None, stage_filter: Optional[str] = None,
        compare_override: Optional[str] = None, runs_base_dir: Path = Path("data/runs"),
        include_logs: bool = False, dag_name: Optional[str] = None, full: bool = False,
        sample_size: int = 100, strict_lineage: bool = False,
    ) -> Dict[str, Any]:
        if int(sample_size) < 0:
            raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Invalid sample_size={sample_size} (must be >= 0).")
        if dag_name and dag_name.strip():
            get_dag_spec(self.config, dag_name)
        run_dir = self.resolve_run_dir(run_override, runs_base_dir=runs_base_dir, dag_name=dag_name)
        eff_stg = stage_filter.strip() if (stage_filter and stage_filter.strip()) else None
        if eff_stg:
            known_ids = {s if isinstance(s, str) else str(s["id"]) for s in get_dag_spec(self.config, dag_name)["execution_order"]} if (dag_name and dag_name.strip()) else get_all_dag_stage_ids(self.config)
            if eff_stg not in known_ids and not any(eff_stg in d.name for d in run_dir.iterdir() if d.is_dir()):
                raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Unknown DAG stage filter: '{stage_filter}'.")
        r1_rows, r2_rows, anomalies, event_rows = self.inspect_telemetry_parquets(run_dir, stage_filter=eff_stg, include_logs=include_logs)
        r4_rows, ascii_alerts = self.inspect_parquets_and_reports(run_dir, stage_filter=eff_stg)
        comp_rows: List[Tuple[str, ...]] = []
        lineage_rows: List[Tuple[str, ...]] = []
        lineage_drifts: List[str] = []
        delta_tables: List[Tuple[str, ...]] = []
        sample_report: Dict[str, Any] = {"spine_table": None, "sample_size_requested": int(sample_size), "sample_size_actual": 0, "sample_h3_res12": [], "tables": [], "divergent_columns": []}
        if compare_override and compare_override.strip():
            ref_dir = self.resolve_run_dir(compare_override, runs_base_dir=runs_base_dir)
            comp_rows = self.compare_capsules(run_dir, ref_dir, stage_filter=eff_stg)
            lineage_rows, lineage_drifts = self.compare_capsule_lineages(run_dir, ref_dir)
            delta_tables, common_tables = self.compare_stage_tables(run_dir, ref_dir, stage_filter=eff_stg)
            sample_report = self.compare_value_samples_100_rows(common_tables, sample_size=sample_size)
            anomalies.extend(lineage_drifts)
        print(f"=== 🔎 TIME CAPSULE FORENSICS: {run_dir.name} ===")
        if r1_rows:
            if full or eff_stg:
                print(format_ascii_table(R1_HEADERS, [tuple(str(x) for x in r) for r in r1_rows]))
            else:
                r4_map = {(r[0].split("_", 1)[1] if "_" in r[0] and r[0].split("_", 1)[0].isdigit() else r[0]): (r[2], r[4]) for r in r4_rows}
                c_hdr = R1_COMPACT_HEADERS + (("Rows", "Size_MB") if r4_rows else ())
                c_rows = [tuple(str(r[i]) for i in R1_COMPACT_INDICES) + ((r4_map[str(r[1])] if str(r[1]) in r4_map else ("-", "-")) if r4_rows else ()) for r in r1_rows]
                print(format_ascii_table(c_hdr, c_rows))
        if r2_rows:
            print(format_ascii_table(("Stage_ID", "Sub_Step", "Ticks", "Dur_s", "Peak_RAM", "V1_CPU", "V2_CPU", "V_Imb", "Done", "Total", "Avg_Req_s", "Peak_Req_s"), [tuple(str(x) for x in r) for r in r2_rows]) if (full or eff_stg) else f"R2_SubSteps: {len(r2_rows)} rows omitted (use stage=<id> or full=1)")
        if r4_rows:
            if full or eff_stg or not r1_rows:
                print(format_ascii_table(("Stage_Dir", "Parquets", "Total_Rows", "Row_Groups", "Size_MB"), r4_rows))
            else:
                print(f"R4_Parquets: {len(r4_rows)} stages, {sum(int(r[1]) for r in r4_rows)} files, {sum(int(r[2]) for r in r4_rows)} rows, {sum(float(r[4]) for r in r4_rows):.3f} MB (use stage=<id> or full=1)")
        if event_rows:
            print(format_ascii_table(("ID", "Elapsed_s", "Stage_ID", "Level", "Logger", "Message"), [tuple(str(x) for x in r) for r in event_rows]))
        if comp_rows:
            print(format_ascii_table(("Stage_ID", "Dur_New", "Dur_Ref", "Delta_Dur", "RAM_New", "RAM_Ref", "Delta_RAM", "Rows_New", "Rows_Ref", "Delta_Rows", "Delta_V1", "Delta_V2", "Delta_3C", "Delta_Spill", "Delta_Tmp"), comp_rows))
        if lineage_rows:
            print(format_ascii_table(("Field", "New", "Ref", "Status"), lineage_rows))
        if delta_tables and (full or any(r[4] != "MATCH" for r in delta_tables)):
            print(format_ascii_table(("Table", "Rows_New", "Rows_Ref", "Delta_Rows", "Status"), delta_tables))
        if sample_report["tables"]:
            sum_rows, div_rows = self.format_sample_comparison_table(sample_report)
            print(f"Sample Value Diff (N={sample_report['sample_size_actual']} h3_res12, spine={sample_report['spine_table']})")
            print(format_ascii_table(("Table", "Key", "Rows", "Cols", "Exact_%", "Max_Abs", "Max_Rel", "Null_Delta_%", "Worst_Col"), sum_rows))
            if div_rows:
                print(format_ascii_table(("Table", "Column", "Exact_%", "Max_Abs", "Max_Rel", "Null_Delta_%"), div_rows))
        for al in anomalies + ascii_alerts:
            print(f"  -> {al}")
        exit_code = 1 if (any("[FAIL-TEMP-SPILL-LEAK]" in a for a in anomalies) or (strict_lineage and bool(lineage_drifts))) else 0
        return {"run_dir": run_dir, "r1_stages": r1_rows, "r2_substeps": r2_rows, "r4_parquets": r4_rows, "events": event_rows, "anomalies": anomalies, "ascii_alerts": ascii_alerts, "comparison": comp_rows, "lineage_comparison": lineage_rows, "lineage_drifts": lineage_drifts, "delta_tables": delta_tables, "sample_comparison": sample_report, "exit_code": exit_code}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Inspect Time Capsule telemetry_*.parquet, Parquets, and ASCII alerts.")
    for flag in ("--run", "--dag", "--stage", "--compare"):
        parser.add_argument(flag, type=str, default=None)
    for flag in ("--full", "--logs", "--strict-lineage"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--sample-size", type=int, default=100)
    args = parser.parse_args(argv)
    res = InspectCapsuleTool().execute(run_override=args.run, stage_filter=args.stage, compare_override=args.compare, include_logs=bool(args.logs), dag_name=args.dag, full=bool(args.full), sample_size=int(args.sample_size), strict_lineage=bool(args.strict_lineage))
    if int(res["exit_code"]) != 0:
        sys.exit(int(res["exit_code"]))


__all__ = ["InspectCapsuleTool", "main"]

if __name__ == "__main__":
    main()
