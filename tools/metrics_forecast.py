# tools/metrics_forecast.py

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.utils_logging_cli import backfill_metrics_registry, reconcile_crescendo_matrix_from_runs
from tools.base_tool import BaseCLITool
from tools.mixins.metrics_forecast import (
    FORECAST_SCENARIOS,
    TILES_HASH_GTFS_COUPLING_NOTE,
    VALID_CACHE_MODES,
    VALID_SCENARIO_FILTERS,
    MetricsAggregatorMixin,
    MetricsColdWarmMixin,
    MetricsForecasterMixin,
    MetricsMatrixMixin,
    MetricsPlotterMixin,
)


class MetricsForecastTool(MetricsMatrixMixin, MetricsPlotterMixin, MetricsForecasterMixin, MetricsColdWarmMixin, MetricsAggregatorMixin, BaseCLITool):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] [REG-VAL-11] Multi-DAG metrics summary, forecaster, SVG dashboard, and 3x4 matrix CLI."""

    def execute(
        self,
        mode: str = "summary",
        dag_filter: Optional[str] = None,
        profile_override: Optional[str] = None,
        toi_override: Optional[str] = None,
        tiles_override: Optional[int] = None,
        scenario: str = "all",
        cache_mode: str = "cold",
        backfill: bool = False,
        metrics_dir: Optional[Path] = None,
        runs_base_dir: Optional[Path] = None,
        out_path: Optional[Path] = None,
        border_runs: Optional[str] = None,
        border_json: Optional[Path] = None,
        set_cell: Optional[str] = None,
        out_md: Optional[Path] = None,
    ) -> Dict[str, Any]:
        norm_mode = str(mode).strip().lower()
        if norm_mode not in ("summary", "forecast", "chart", "matrix"):
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid mode '{mode}': expected 'summary', 'forecast', 'chart', or 'matrix'."
            )

        m_dir = (
            Path(metrics_dir)
            if metrics_dir is not None
            else Path(str(self.config["global.metrics_dir"]).strip().strip('"').strip("'"))
        )
        r_dir = (
            Path(runs_base_dir)
            if runs_base_dir is not None
            else Path(str(self.config["global.output_base_dir"]).strip().strip('"').strip("'"))
        )

        backfill_info: Optional[Dict[str, Any]] = None
        if backfill:
            backfill_info = backfill_metrics_registry(r_dir, m_dir, config=self.config)

        if norm_mode == "matrix":
            res_mat = self.run_metrics_matrix(m_dir, r_dir, set_cell=set_cell, out_md=out_md)
            res_mat["backfill"] = backfill_info
            print(res_mat["report"])
            return res_mat

        if norm_mode == "summary":
            run_rows, stage_rows = self.load_registry_tables(m_dir, dag_filter=dag_filter, profile_filter=profile_override)
            summary = self.compute_unit_cost_summary(run_rows, stage_rows)
            report = self.render_metrics_summary(summary, backfill_info=backfill_info)
            print(report)
            return {"mode": "summary", "metrics_dir": m_dir, "backfill": backfill_info, "summary": summary, "report": report}

        if norm_mode == "chart":
            run_rows, stage_rows = self.load_registry_tables(m_dir, dag_filter=None, profile_filter=None)
            summary = self.compute_unit_cost_summary(run_rows, stage_rows)
            target_info = self.resolve_forecast_target_tiles(
                self.config, profile_override=profile_override, toi_override=toi_override, tiles_override=tiles_override
            )
            default_border_json = m_dir / "border_convergence.json"
            if border_runs is not None and str(border_runs).strip():
                border_data = self.resolve_border_convergence_series(border_runs_spec=border_runs, runs_base_dir=r_dir)
                m_dir.mkdir(parents=True, exist_ok=True)
                tmp_border = m_dir / f".border_convergence.json.tmp.{os.getpid()}"
                try:
                    tmp_border.write_text(json.dumps(border_data, indent=2) + "\n", encoding="utf-8")
                    os.replace(tmp_border, default_border_json)
                except OSError as exc:
                    tmp_border.unlink(missing_ok=True)
                    raise RuntimeError(f"[TOOL-DEVEX-09] [GLOBAL-ARC-27] Failed persisting border convergence JSON {default_border_json}: {exc}") from exc
            elif border_json is not None:
                border_data = self.resolve_border_convergence_series(border_json_path=border_json)
            elif default_border_json.is_file():
                border_data = self.resolve_border_convergence_series(border_json_path=default_border_json)
            else:
                border_data = []
            chart_series = self.build_chart_series(run_rows, stage_rows, summary, target_info, border_data=border_data)
            matrix_cells = reconcile_crescendo_matrix_from_runs(m_dir, r_dir)
            matrix_html = self.build_matrix_html_section(matrix_cells)
            eff_out = Path(out_path) if out_path is not None else (m_dir / "metrics_charts.html")
            written = self.render_metrics_charts_html(chart_series, eff_out, matrix_html=matrix_html)
            print(f"[TOOL-DEVEX-09] Wrote standalone metrics SVG dashboard: {written}")
            return {
                "mode": "chart", "metrics_dir": m_dir, "backfill": backfill_info, "target": target_info,
                "summary": summary, "chart_series": chart_series, "out_path": written,
            }

        run_rows, stage_rows = self.load_registry_tables(m_dir, dag_filter=None, profile_filter=None)
        summary = self.compute_unit_cost_summary(run_rows, stage_rows)
        target_info = self.resolve_forecast_target_tiles(
            self.config, profile_override=profile_override, toi_override=toi_override, tiles_override=tiles_override
        )
        priors = self.load_forecast_priors(self.config)
        max_timeout_sec = float(self.config["batch.max_timeout_sec"])
        matrix = self.build_four_scenarios_matrix(
            int(target_info["tiles_count"]), summary, scenario_filter=scenario, cache_mode=cache_mode, priors=priors, max_timeout_sec=max_timeout_sec
        )
        report = self.render_metrics_forecast(target_info, matrix, summary, cache_mode=cache_mode, max_timeout_sec=max_timeout_sec)
        print(report)
        return {
            "mode": "forecast", "cache_mode": cache_mode, "priors": priors, "metrics_dir": m_dir,
            "backfill": backfill_info, "target": target_info, "summary": summary, "matrix": matrix, "report": report,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="[TOOL-DEVEX-09] Multi-DAG metrics registry summary, scaling forecaster, SVG dashboard, and 3x4 matrix."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--summary", action="store_true", help="Display calibrated multi-DAG unit costs and resource peaks.")
    group.add_argument("--forecast", action="store_true", help="Extrapolate wall time, RAM, and disk across N H3 Res 6 tiles.")
    group.add_argument("--chart", action="store_true", help="Generate standalone dark-mode HTML5/SVG metrics dashboard.")
    group.add_argument("--matrix", action="store_true", help="Reconcile and export the 3x4 Crescendo matrix Parquet and Markdown report.")
    parser.add_argument("--backfill", action="store_true", help="Backfill run capsules into metrics Parquets before reading.")
    parser.add_argument("--dag", type=str, default=None, help="Filter summary by DAG (iso|infra|overture|exports).")
    parser.add_argument("--profile", type=str, default=None, help="Profile ID for summary filtering or forecast tile scope.")
    parser.add_argument("--toi", type=str, default=None, help="TOI slug for forecast H3 Res 6 tile resolution.")
    parser.add_argument("--tiles", type=int, default=None, help="Explicit positive count of H3 Res 6 tiles for forecast.")
    parser.add_argument("--scenario", type=str, default="all", help="Renewal scenario filter (all|full_rebuild|gtfs_only|osm_pbf_only|overture_only).")
    parser.add_argument("--cache-mode", type=str, default="cold", help="Cache regime for forecast (cold|warm; default cold).")
    parser.add_argument("--out", type=str, default=None, help="Output HTML path for --chart (defaults to <metrics_dir>/metrics_charts.html).")
    parser.add_argument("--border-runs", type=str, default=None, help="Comma-separated border convergence runs (ref:RUN,k1:RUN,k2:RUN,k3:RUN).")
    parser.add_argument("--border-json", type=str, default=None, help="Precomputed border convergence JSON path for --chart.")
    parser.add_argument("--set-cell", type=str, default=None, help="Manual override for --matrix (e.g. 'P1_A1:DONE:<run_id>' or 'P1_A2:TODO').")
    parser.add_argument("--out-md", type=str, default=None, help="Output Markdown path for --matrix (defaults to <metrics_dir>/crescendo_matrix_report.md).")
    parser.add_argument("--metrics-dir", type=str, default=None, help="Override metrics registry directory.")
    parser.add_argument("--runs-dir", type=str, default=None, help="Override runs base directory for --backfill, --border-runs, or --matrix.")
    args = parser.parse_args(argv)
    mode = "matrix" if args.matrix else ("chart" if args.chart else ("forecast" if args.forecast else "summary"))
    MetricsForecastTool().execute(
        mode=mode,
        dag_filter=args.dag,
        profile_override=args.profile,
        toi_override=args.toi,
        tiles_override=args.tiles,
        scenario=args.scenario,
        cache_mode=args.cache_mode,
        backfill=args.backfill,
        metrics_dir=Path(args.metrics_dir) if args.metrics_dir else None,
        runs_base_dir=Path(args.runs_dir) if args.runs_dir else None,
        out_path=Path(args.out) if args.out else None,
        border_runs=args.border_runs,
        border_json=Path(args.border_json) if args.border_json else None,
        set_cell=args.set_cell,
        out_md=Path(args.out_md) if args.out_md else None,
    )
    return 0


__all__ = [
    "FORECAST_SCENARIOS",
    "VALID_CACHE_MODES",
    "VALID_SCENARIO_FILTERS",
    "TILES_HASH_GTFS_COUPLING_NOTE",
    "MetricsForecastTool",
    "main",
]

if __name__ == "__main__":
    sys.exit(main())
