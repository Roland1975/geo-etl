# tools/capsule_audit.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.utils.utils_dag_routing import get_stage_dir_name
from core.utils.utils_execution import resolve_active_overture_release
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool

__all__ = ["CapsuleAuditTool", "main"]


class CapsuleAuditTool(BaseCLITool):
    """
    [TOOL-DEVEX-06], [REG-WIDE-02], [GLOBAL-ARC-23], [GLOBAL-ARC-27] & [GLOBAL-ARC-35]
    Standalone CLI running Stage 52 wide_feature 5 blind-spot probes on an existing ISO Time Capsule
    and generating reports/audit_wide_blind_spots.parquet + 02_report_wide_feature_blind_spots.html.
    """

    def _discover_run_audit_inputs(self, run_dir: Path) -> Dict[str, Optional[str]]:
        """1. Discovers Stage 52 wide Parquets (Fail-Fast) and optional upstream/Overture Parquets."""
        w52_dir = run_dir / get_stage_dir_name(self.config, "build_wide_feature_table_res12")
        pq_bool = w52_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = w52_dir / "wide_feature_count_res12.parquet"
        if not pq_bool.is_file() or not pq_cnt.is_file():
            raise FileNotFoundError(
                f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Missing Stage 52 wide_feature Parquets in '{w52_dir.as_posix()}'."
            )

        inputs: Dict[str, Optional[str]] = {
            "stage52_dir": w52_dir.as_posix(),
            "bool_expr": f"read_parquet('{pq_bool.as_posix()}')",
            "count_expr": f"read_parquet('{pq_cnt.as_posix()}')",
        }
        opt_specs = (
            ("magnet_index_expr", "build_daas_index_res12", "super_magnet_index.parquet"),
            ("origins_res11_expr", "prep_origins_res11", "origins_res11.parquet"),
            ("targets_0d_expr", "prep_targets_0d_point", "targets_0d_point_res11.parquet"),
            ("targets_1d_expr", "prep_targets_1d_line", "targets_1d_line_res11.parquet"),
            ("targets_2d_s1_expr", "prep_targets_2d_single_street", "targets_2d_single_street.parquet"),
            ("targets_2d_sn_expr", "prep_targets_2d_multi_street", "targets_2d_multi_street.parquet"),
            ("tt_edges_expr", "backprop_tt_edges_res12", "res12_tt_edges.parquet"),
            ("division_lookup_expr", "build_road_magnets_res12", "division_lookup.parquet"),
        )
        for key, stage_id, fname in opt_specs:
            p = run_dir / get_stage_dir_name(self.config, stage_id) / fname
            inputs[key] = f"read_parquet('{p.as_posix()}')" if p.is_file() else None

        div_bridge_expr: Optional[str] = None
        div_contours_expr: Optional[str] = None
        if "global.overture_base_dir" in self.config and "ingest_overture_transit.overture_source_dataset" in self.config:
            ov_base_raw = str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'")
            ov_base_cand = self.root_dir / ov_base_raw
            ov_base = ov_base_cand if ov_base_cand.is_dir() else Path(ov_base_raw)
            ds_name = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
            try:
                rel_name = resolve_active_overture_release(self.config)
            except (FileNotFoundError, KeyError, ValueError):
                rel_name = ""
            derived_dir = ov_base / rel_name / ds_name / "derived" / "divisions" if rel_name else None
            if derived_dir is not None and derived_dir.is_dir():
                br_p = derived_dir / "division_h3_res9_bridge.parquet"
                if br_p.is_file():
                    div_bridge_expr = f"read_parquet('{br_p.as_posix()}')"
                for cname in ("division_L4_locality.parquet", "country_envelopes.parquet"):
                    c_p = derived_dir / cname
                    if c_p.is_file():
                        div_contours_expr = f"read_parquet('{c_p.as_posix()}')"
                        break
        inputs["div_bridge_expr"] = div_bridge_expr
        inputs["div_contours_expr"] = div_contours_expr
        return inputs

    def execute(
        self,
        run_override: Optional[str] = None,
        out_override: Optional[str] = None,
        runs_base_dir: Path = Path("data/runs"),
    ) -> Dict[str, Any]:
        """2. Runs the 5 blind-spot probes via WideFeatureTableRes12Processor and prints an ASCII summary."""
        inspector = InspectCapsuleTool(root_dir=self.root_dir, config=self.config)
        run_dir = inspector.resolve_run_dir(run_override, runs_base_dir=runs_base_dir, dag_name="iso")
        inp = self._discover_run_audit_inputs(run_dir)
        out_dir = Path(str(inp["stage52_dir"]))
        out_html_ov: Optional[Path] = None
        if out_override and out_override.strip():
            raw_out = Path(out_override.strip())
            out_html_ov = raw_out if raw_out.is_absolute() else (self.root_dir / raw_out)

        conn = get_duckdb_connection(self.config, context_id="capsule_audit")
        try:
            proc = WideFeatureTableRes12Processor(conn, config=self.config)
            audit_pq, report_html, payload = proc.generate_wide_res12_blind_spots_audit(
                out_dir=out_dir,
                bool_expr=str(inp["bool_expr"]),
                count_expr=str(inp["count_expr"]),
                magnet_index_expr=inp["magnet_index_expr"],
                origins_res11_expr=inp["origins_res11_expr"],
                targets_0d_expr=inp["targets_0d_expr"],
                targets_1d_expr=inp["targets_1d_expr"],
                targets_2d_s1_expr=inp["targets_2d_s1_expr"],
                targets_2d_sn_expr=inp["targets_2d_sn_expr"],
                tt_edges_expr=inp["tt_edges_expr"],
                division_lookup_expr=inp["division_lookup_expr"],
                div_bridge_expr=inp["div_bridge_expr"],
                div_contours_expr=inp["div_contours_expr"],
                out_html_override=out_html_ov,
                run_label=run_dir.name,
            )
        finally:
            conn.close()

        table_rows: List[Tuple[str, ...]] = [
            (str(r["probe_id"]), str(r["status"]), str(r["metric_key"]), f"{float(r['metric_value']):g}", str(r["detail"]))
            for r in payload["summary_rows"]
        ]
        print(f"=== STAGE 52 BLIND-SPOTS AUDIT — {run_dir.name} ===")
        print(format_ascii_table(("Probe_ID", "Status", "Metric", "Value", "Detail"), table_rows))
        print(f"Audit Parquet : {audit_pq.as_posix()}")
        print(f"HTML/SVG Report: {report_html.as_posix()}")
        return {
            "run_dir": run_dir,
            "audit_parquet": audit_pq,
            "report_html": report_html,
            "payload": payload,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Stage 52 wide_feature 5 blind-spot probes and generate standalone HTML/SVG audit report."
    )
    parser.add_argument("--run", default=None, help="ISO Time Capsule run ID or directory path (defaults to latest ISO_*).")
    parser.add_argument("--out", default=None, help="Optional output HTML path override.")
    parser.add_argument("--runs-dir", default="data/runs", help="Base runs directory (default: data/runs).")
    args = parser.parse_args(argv)
    CapsuleAuditTool().execute(
        run_override=args.run,
        out_override=args.out,
        runs_base_dir=Path(args.runs_dir),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
