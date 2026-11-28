# tools/metrics_forecast.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.utils_logging_cli import backfill_metrics_registry
from tools.base_tool import BaseCLITool
from tools.mixins.metrics_forecast import (
    FORECAST_SCENARIOS,
    TILES_HASH_GTFS_COUPLING_NOTE,
    VALID_SCENARIO_FILTERS,
    MetricsAggregatorMixin,
    MetricsForecasterMixin,
)


class MetricsForecastTool(MetricsForecasterMixin, MetricsAggregatorMixin, BaseCLITool):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] [REG-VAL-11] Multi-DAG metrics summary and N-tile H3 Res 6 scaling forecaster CLI."""

    def execute(
        self,
        mode: str = "summary",
        dag_filter: Optional[str] = None,
        profile_override: Optional[str] = None,
        toi_override: Optional[str] = None,
        tiles_override: Optional[int] = None,
        scenario: str = "all",
        backfill: bool = False,
        metrics_dir: Optional[Path] = None,
        runs_base_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        norm_mode = str(mode).strip().lower()
        if norm_mode not in ("summary", "forecast"):
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid mode '{mode}': expected 'summary' or 'forecast'."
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

        if norm_mode == "summary":
            run_rows, stage_rows = self.load_registry_tables(
                m_dir,
                dag_filter=dag_filter,
                profile_filter=profile_override,
            )
            summary = self.compute_unit_cost_summary(run_rows, stage_rows)
            report = self.render_metrics_summary(summary, backfill_info=backfill_info)
            print(report)
            return {
                "mode": "summary",
                "metrics_dir": m_dir,
                "backfill": backfill_info,
                "summary": summary,
                "report": report,
            }

        run_rows, stage_rows = self.load_registry_tables(
            m_dir,
            dag_filter=None,
            profile_filter=None,
        )
        summary = self.compute_unit_cost_summary(run_rows, stage_rows)
        target_info = self.resolve_forecast_target_tiles(
            self.config,
            profile_override=profile_override,
            toi_override=toi_override,
            tiles_override=tiles_override,
        )
        matrix = self.build_four_scenarios_matrix(
            int(target_info["tiles_count"]),
            summary,
            scenario_filter=scenario,
        )
        report = self.render_metrics_forecast(target_info, matrix, summary)
        print(report)
        return {
            "mode": "forecast",
            "metrics_dir": m_dir,
            "backfill": backfill_info,
            "target": target_info,
            "summary": summary,
            "matrix": matrix,
            "report": report,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="[TOOL-DEVEX-09] Multi-DAG metrics registry summary and H3 Res 6 scaling forecaster."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--summary", action="store_true", help="Display calibrated multi-DAG unit costs and resource peaks.")
    group.add_argument("--forecast", action="store_true", help="Extrapolate wall time, RAM, and disk across N H3 Res 6 tiles.")
    parser.add_argument("--backfill", action="store_true", help="Backfill run capsules into metrics Parquets before reading.")
    parser.add_argument("--dag", type=str, default=None, help="Filter summary by DAG (iso|infra|overture).")
    parser.add_argument("--profile", type=str, default=None, help="Profile ID for summary filtering or forecast tile scope.")
    parser.add_argument("--toi", type=str, default=None, help="TOI slug for forecast H3 Res 6 tile resolution.")
    parser.add_argument("--tiles", type=int, default=None, help="Explicit positive count of H3 Res 6 tiles for forecast.")
    parser.add_argument("--scenario", type=str, default="all", help="Renewal scenario filter (all|full_rebuild|gtfs_only|osm_pbf_only|overture_only).")
    parser.add_argument("--metrics-dir", type=str, default=None, help="Override metrics registry directory.")
    parser.add_argument("--runs-dir", type=str, default=None, help="Override runs base directory for --backfill.")
    args = parser.parse_args(argv)
    mode = "forecast" if args.forecast else "summary"
    MetricsForecastTool().execute(
        mode=mode,
        dag_filter=args.dag,
        profile_override=args.profile,
        toi_override=args.toi,
        tiles_override=args.tiles,
        scenario=args.scenario,
        backfill=args.backfill,
        metrics_dir=Path(args.metrics_dir) if args.metrics_dir else None,
        runs_base_dir=Path(args.runs_dir) if args.runs_dir else None,
    )
    return 0


__all__ = [
    "FORECAST_SCENARIOS",
    "VALID_SCENARIO_FILTERS",
    "TILES_HASH_GTFS_COUPLING_NOTE",
    "MetricsForecastTool",
    "main",
]

if __name__ == "__main__":
    sys.exit(main())
