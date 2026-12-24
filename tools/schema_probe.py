# tools/schema_probe.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.utils.utils_dag_routing import (
    get_all_dag_stage_ids,
    get_dag_spec,
    get_stage_dir_name,
    list_registered_dags,
    resolve_stage_dag,
)
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool, _ALERT_LINE_RE, _MULTI_WS_RE
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import SsotImpactResolverMixin


class SchemaProbeTool(BaseCLITool):
    """[TOOL-DEVEX-08] Read-only Multi-DAG Parquet metadata/schema, audit_*.parquet & report alert probe (<= 4096 B)."""

    def _resolve_stage_dir(self, run_dir: Path, stage_id: str, stage_dag: str) -> Path:
        expected_name = get_stage_dir_name(self.config, stage_id, dag_name=stage_dag)
        direct = run_dir / expected_name
        if direct.is_dir():
            return direct
        for child in sorted(run_dir.iterdir()):
            if child.is_dir() and (child.name == stage_id or child.name.endswith(f"_{stage_id}")):
                return child
        raise FileNotFoundError(
            f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Stage directory not found for '{stage_id}' in '{run_dir.as_posix()}'."
        )

    @staticmethod
    def _probe_data_parquets(conn: Any, stage_dir: Path) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for pq_path in sorted(stage_dir.glob("*.parquet")):
            p_sql = pq_path.as_posix().replace("'", "''")
            size_mb = round(pq_path.stat().st_size / 1048576.0, 3)
            q_meta = (
                "SELECT COUNT(DISTINCT row_group_id), COALESCE(SUM(rg_rows), 0), "
                "COALESCE(STRING_AGG(DISTINCT comp, ','), 'NONE') FROM ("
                "SELECT row_group_id, MAX(row_group_num_rows) AS rg_rows, MIN(compression) AS comp "
                f"FROM parquet_metadata('{p_sql}') GROUP BY row_group_id)"
            )
            row_m = conn.execute(q_meta).fetchone() or (0, 0, "NONE")
            desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{p_sql}') LIMIT 0").fetchall()
            cols = [(str(r[0]), str(r[1])) for r in desc_rows]
            results.append({"file": pq_path.name, "rows": int(row_m[1]), "row_groups": int(row_m[0]), "size_mb": size_mb, "codec": str(row_m[2]), "columns": cols})
        return results

    @staticmethod
    def _probe_audit_parquets(conn: Any, stage_dir: Path) -> List[Dict[str, Any]]:
        rep_dir = stage_dir / "reports"
        if not rep_dir.is_dir():
            return []
        results: List[Dict[str, Any]] = []
        for pq_path in sorted(rep_dir.glob("audit_*.parquet")):
            p_sql = pq_path.as_posix().replace("'", "''")
            cnt_row = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{p_sql}')").fetchone() or (0,)
            cur = conn.execute(f"SELECT * FROM read_parquet('{p_sql}') LIMIT 5")
            cols = [str(d[0]) for d in (cur.description or [])]
            sample_rows = [tuple(r) for r in cur.fetchall()]
            results.append({"file": f"reports/{pq_path.name}", "rows": int(cnt_row[0]), "columns": cols, "sample_rows": sample_rows})
        return results

    @staticmethod
    def _probe_report_txt_alerts(stage_dir: Path) -> Tuple[List[Dict[str, Any]], List[str]]:
        rep_dir = stage_dir / "reports"
        if not rep_dir.is_dir():
            return [], []
        report_files: List[Dict[str, Any]] = []
        alerts: List[str] = []
        for tf in sorted(rep_dir.glob("*.txt")):
            if "audit_samples_" in tf.name:
                continue
            lines = tf.read_text(encoding="utf-8", errors="replace").splitlines()
            report_files.append(
                {"file": f"reports/{tf.name}", "lines": len(lines), "size_kb": round(tf.stat().st_size / 1024.0, 2)}
            )
            for ln in lines:
                if _ALERT_LINE_RE.search(ln):
                    alerts.append(f"reports/{tf.name}: {_MULTI_WS_RE.sub(' ', ln.strip())}")
        return report_files, alerts

    def _resolve_stage_id_and_dag(self, stage_id: str, clean_dag: Optional[str]) -> Tuple[str, str]:
        clean_stage = stage_id.strip()
        if clean_dag:
            order = get_dag_spec(self.config, clean_dag)["execution_order"]
            if clean_stage.isdigit():
                target_idx = int(clean_stage)
                for entry in order:
                    if isinstance(entry, dict) and "idx" in entry and "id" in entry and int(entry["idx"]) == target_idx:
                        return str(entry["id"]), clean_dag
                raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Unknown DAG stage: '{stage_id}'.")
            known_ids = {s if isinstance(s, str) else str(s["id"]) for s in order}
            if clean_stage not in known_ids:
                raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Unknown DAG stage: '{stage_id}'.")
            return clean_stage, clean_dag
        if clean_stage.isdigit():
            target_idx = int(clean_stage)
            matches: List[Tuple[str, str]] = [
                (d_name, str(entry["id"]))
                for d_name in list_registered_dags(self.config)
                for entry in get_dag_spec(self.config, d_name)["execution_order"]
                if isinstance(entry, dict) and "idx" in entry and "id" in entry and int(entry["idx"]) == target_idx
            ]
            if len(matches) == 1:
                return matches[0][1], matches[0][0]
            if len(matches) > 1:
                cand = ", ".join(f"{d}:{s}" for d, s in matches)
                raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Ambiguous numeric stage '{stage_id}' across DAGs ({cand}); specify dag=.")
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Unknown DAG stage: '{stage_id}'.")
        if clean_stage not in get_all_dag_stage_ids(self.config):
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] Unknown DAG stage: '{stage_id}'.")
        return clean_stage, resolve_stage_dag(self.config, clean_stage)

    def execute(
        self,
        stage_id: str,
        run_override: Optional[str] = None,
        dag_name: Optional[str] = None,
        max_bytes: int = 4096,
        runs_base_dir: Path = Path("data/runs"),
    ) -> Dict[str, Any]:
        if not stage_id or not stage_id.strip():
            raise ValueError("[TOOL-DEVEX-08] [GLOBAL-ARC-27] Stage argument must be non-empty.")
        if max_bytes < 256:
            raise ValueError(f"[TOOL-DEVEX-08] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        clean_dag = dag_name.strip() if (dag_name and dag_name.strip()) else None
        clean_stage, stage_dag = self._resolve_stage_id_and_dag(stage_id, clean_dag)
        run_dir = InspectCapsuleTool(root_dir=self.root_dir, config=self.config).resolve_run_dir(
            run_override=run_override,
            runs_base_dir=runs_base_dir,
            dag_name=(stage_dag if not run_override else clean_dag),
        )
        stage_dir = self._resolve_stage_dir(run_dir, clean_stage, stage_dag)
        conn = get_duckdb_connection(self.config, context_id="schema_probe")
        try:
            data_pqs = self._probe_data_parquets(conn, stage_dir)
            audit_pqs = self._probe_audit_parquets(conn, stage_dir)
        finally:
            conn.close()
        rep_files, alerts = self._probe_report_txt_alerts(stage_dir)

        target_lines = [f"run={run_dir.name} | dag={stage_dag} | stage={clean_stage} | dir={stage_dir.name}"]
        data_lines: List[str] = []
        for item in data_pqs:
            cols_list = item["columns"]
            col_spec = (
                ", ".join(f"{cn}:{ct}" for cn, ct in cols_list[:12]) + f", ... (+{len(cols_list) - 12} more cols)"
                if len(cols_list) > 20
                else ", ".join(f"{cn}:{ct}" for cn, ct in cols_list)
            )
            data_lines.append(
                f"{item['file']} | rows={item['rows']} rg={item['row_groups']} size={item['size_mb']:.3f}MB codec={item['codec']} cols={len(cols_list)} | {col_spec}"
            )
        audit_lines: List[str] = []
        for item in audit_pqs:
            audit_lines.append(f"{item['file']} | rows={item['rows']} | cols={','.join(item['columns'])}")
            for sr in item["sample_rows"]:
                audit_lines.append(f"  row: {' | '.join(str(v) for v in sr)}")
        alert_lines: List[str] = [
            f"file: {rf['file']} ({rf['lines']}L, {rf['size_kb']:.2f}KB)" for rf in rep_files
        ] + [f"alert: {al}" for al in alerts]

        sections: List[Tuple[str, List[str]]] = [
            ("PROBE TARGET", target_lines),
            ("DATA PARQUETS", data_lines),
            ("AUDIT PARQUETS", audit_lines),
            ("REPORT TXT ALERTS", alert_lines),
        ]
        report, truncated = SsotImpactResolverMixin.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {
            "run_dir": run_dir, "stage_dir": stage_dir, "stage_id": clean_stage, "dag": stage_dag,
            "data_parquets": data_pqs, "audit_parquets": audit_pqs, "report_files": rep_files,
            "alerts": alerts, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated,
        }


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Read-only Parquet metadata/schema & stage audit probe (<= 4096 B).")
    parser.add_argument("--stage", type=str, required=True, help="Target DAG stage_id or numeric stage index (ISO, INFRA, OVERTURE, or EXPORTS).")
    parser.add_argument("--run", type=str, default=None, help="Optional Time Capsule run directory or name.")
    parser.add_argument("--dag", type=str, default=None, help="Optional DAG name override (iso|infra|overture|exports).")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    args = parser.parse_args(argv)
    SchemaProbeTool().execute(stage_id=args.stage, run_override=args.run, dag_name=args.dag, max_bytes=args.max_bytes)


__all__ = ["SchemaProbeTool", "main"]

if __name__ == "__main__":
    main()
