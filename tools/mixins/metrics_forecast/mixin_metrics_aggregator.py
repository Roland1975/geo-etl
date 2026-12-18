# tools/mixins/metrics_forecast/mixin_metrics_aggregator.py

from pathlib import Path
import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow.parquet as pq

from core.utils.utils_stats import format_ascii_table
from tools.mixins.metrics_forecast.mixin_metrics_cold_warm import MetricsColdWarmMixin

VALID_DAG_FILTERS: Tuple[str, ...] = ("iso", "infra", "overture", "exports")
CANONICAL_COST_BUCKETS: Tuple[str, ...] = ("gtfs_compile", "valhalla_build", "cache_res6", "overture", "iso", "exports", "other")
DIRECT_METRICS: Tuple[str, ...] = (
    "cost_gtfs_compile_s", "cost_valhalla_build_s", "cost_valhalla_build_s_per_gb_pbf", "cost_valhalla_build_s_per_res6",
    "cost_cache_res6_s_per_tile", "cost_overture_s", "cost_iso_s_per_res6", "cost_iso_s_per_10k_res12",
    "max_rss_mb", "valhalla_max_rss_mb", "temp_spill_peak_mb", "osm_pbf_size_mb",
)
SUMMARY_DISPLAY_ROWS: Tuple[Tuple[str, str], ...] = (
    ("cost_gtfs_compile_s", "GTFS Compile (s)"),
    ("cost_valhalla_build_s", "Valhalla Graph Build (s)"),
    ("cost_valhalla_build_s_per_gb_pbf", "Valhalla Build (s/GB PBF)"),
    ("cost_valhalla_build_s_per_res6", "Valhalla Build (s/Res6)"),
    ("cost_cache_res6_s_per_tile", "Res6 Cache Build (s/tile)"),
    ("cost_overture_s", "Overture Ingest (s)"),
    ("cost_iso_s_per_res6", "ISO Pipeline (s/Res6)"),
    ("cost_iso_s_per_10k_res12", "ISO Pipeline (s/10k Res12)"),
    ("max_rss_mb", "ETL Max RSS (MB)"),
    ("valhalla_max_rss_mb", "Valhalla Max RSS (MB)"),
    ("temp_spill_peak_mb", "Temp Spill Peak (MB)"),
    ("disk_output_mb_per_res6", "Disk Output (MB/Res6)"),
    ("iso_disk_mb_per_res6", "ISO Disk (MB/Res6)"),
    ("infra_disk_mb_per_res6", "INFRA Disk (MB/Res6)"),
    ("res12_per_res6_density", "Density (Res12/Res6)"),
)


class MetricsAggregatorMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Loads and aggregates multi-DAG unit costs and resource peaks from Parquet metrics."""

    @staticmethod
    def load_registry_tables(
        metrics_dir: Path,
        dag_filter: Optional[str] = None,
        profile_filter: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        norm_dag = str(dag_filter).strip().lower() if dag_filter is not None and str(dag_filter).strip() else ""
        if norm_dag and norm_dag not in VALID_DAG_FILTERS:
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid dag_filter '{dag_filter}': expected one of {VALID_DAG_FILTERS}."
            )
        norm_profile = str(profile_filter).strip() if profile_filter is not None else ""
        base = Path(metrics_dir)
        run_path = base / "run_metrics.parquet"
        stage_path = base / "stage_metrics.parquet"
        if not run_path.is_file():
            raise FileNotFoundError(
                f"[TOOL-DEVEX-09] [GLOBAL-ARC-46] Missing run_metrics.parquet in {base}. "
                f"Run 'make metrics-summary backfill=1' to populate the registry."
            )
        all_runs: List[Dict[str, Any]] = pq.read_table(run_path).to_pylist()
        all_stages: List[Dict[str, Any]] = pq.read_table(stage_path).to_pylist() if stage_path.is_file() else []
        filtered_runs = [
            row
            for row in all_runs
            if (not norm_dag or str(row["dag_name"]).strip().lower() == norm_dag)
            and (not norm_profile or str(row["profile_id"]).strip() == norm_profile)
        ]
        kept_ids = {str(row["run_id"]) for row in filtered_runs}
        filtered_stages = [st for st in all_stages if str(st["run_id"]) in kept_ids]
        return filtered_runs, filtered_stages

    @staticmethod
    def compute_unit_cost_summary(
        run_rows: Sequence[Mapping[str, Any]],
        stage_rows: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        series: Dict[str, List[float]] = {k: [] for k in DIRECT_METRICS}
        series["disk_output_mb_per_res6"] = []
        series["iso_disk_mb_per_res6"] = []
        series["infra_disk_mb_per_res6"] = []
        series["res12_per_res6_density"] = []
        counts_by_dag: Dict[str, int] = {"total": len(run_rows), "iso": 0, "infra": 0, "overture": 0, "exports": 0}

        for row in run_rows:
            dag_key = str(row["dag_name"]).strip().lower()
            if dag_key in counts_by_dag:
                counts_by_dag[dag_key] += 1
            for col in DIRECT_METRICS:
                val = float(row[col])
                if val > 0.0:
                    series[col].append(val)
            tiles = int(row["res6_tiles_count"])
            disk_mb = float(row["disk_output_mb"])
            res12_cnt = int(row["res12_cells_count"])
            if tiles > 0 and disk_mb > 0.0:
                per_tile_disk = disk_mb / float(tiles)
                series["disk_output_mb_per_res6"].append(per_tile_disk)
                if dag_key == "iso":
                    series["iso_disk_mb_per_res6"].append(per_tile_disk)
                elif dag_key == "infra":
                    series["infra_disk_mb_per_res6"].append(per_tile_disk)
            if dag_key == "iso" and tiles > 0 and res12_cnt > 0:
                series["res12_per_res6_density"].append(float(res12_cnt) / float(tiles))

        metrics: Dict[str, Dict[str, Any]] = {}
        for key, vals in series.items():
            metrics[key] = {
                "samples": len(vals),
                "median": round(statistics.median(vals), 4) if vals else 0.0,
                "mean": round(statistics.mean(vals), 4) if vals else 0.0,
                "max": round(max(vals), 4) if vals else 0.0,
            }

        grouped: Dict[str, List[Mapping[str, Any]]] = {}
        for st in stage_rows:
            bkt = str(st["cost_bucket"]).strip() or "other"
            if bkt not in grouped:
                grouped[bkt] = []
            grouped[bkt].append(st)

        ordered_buckets = [b for b in CANONICAL_COST_BUCKETS if b in grouped] + sorted(
            b for b in grouped if b not in CANONICAL_COST_BUCKETS
        )
        stage_buckets: Dict[str, Dict[str, Any]] = {}
        for bkt in ordered_buckets:
            items = grouped[bkt]
            durs = [float(it["wall_duration_s"]) for it in items if float(it["wall_duration_s"]) > 0.0]
            rss_vals = [float(it["max_rss_mb"]) for it in items]
            val_rss_vals = [float(it["valhalla_max_rss_mb"]) for it in items]
            disk_vals = [float(it["output_size_mb"]) for it in items]
            stage_buckets[bkt] = {
                "stages": len(items),
                "median_dur_s": round(statistics.median(durs), 2) if durs else 0.0,
                "max_rss_mb": round(max(rss_vals), 2) if rss_vals else 0.0,
                "max_val_rss_mb": round(max(val_rss_vals), 2) if val_rss_vals else 0.0,
                "total_disk_mb": round(sum(disk_vals), 2),
            }

        return {
            "counts_by_dag": counts_by_dag,
            "metrics": metrics,
            "stage_buckets": stage_buckets,
            "stage_unit_costs": MetricsColdWarmMixin.compute_stage_cold_warm_rates(run_rows, stage_rows),
        }

    @staticmethod
    def render_metrics_summary(
        summary: Mapping[str, Any],
        backfill_info: Optional[Mapping[str, Any]] = None,
    ) -> str:
        counts = summary["counts_by_dag"]
        metrics = summary["metrics"]
        stage_buckets = summary["stage_buckets"]
        lines: List[str] = [
            "=== [TOOL-DEVEX-09] MULTI-DAG METRICS REGISTRY SUMMARY ===",
            f"Runs: total={counts['total']} (iso={counts['iso']}, infra={counts['infra']}, overture={counts['overture']}, exports={counts['exports']})",
        ]
        if backfill_info is not None:
            lines.append(
                f"Backfill: scanned={backfill_info['scanned']} | "
                f"recorded={backfill_info['recorded']} | skipped={backfill_info['skipped']}"
            )
        metric_rows: List[Tuple[str, ...]] = []
        for key, label in SUMMARY_DISPLAY_ROWS:
            st = metrics[key]
            metric_rows.append(
                (label, str(st["samples"]), f"{st['median']:.2f}", f"{st['mean']:.2f}", f"{st['max']:.2f}")
            )
        lines.append(format_ascii_table(("Metric", "Samples", "Median", "Mean", "Max"), metric_rows))
        if stage_buckets:
            bucket_rows: List[Tuple[str, ...]] = [
                (
                    bkt,
                    str(vals["stages"]),
                    f"{vals['median_dur_s']:.2f}",
                    f"{vals['max_rss_mb']:.1f}",
                    f"{vals['max_val_rss_mb']:.1f}",
                    f"{vals['total_disk_mb']:.2f}",
                )
                for bkt, vals in stage_buckets.items()
            ]
            lines.append(
                format_ascii_table(
                    ("Cost_Bucket", "Stages", "Median_Dur_s", "Max_RSS_MB", "Max_Val_RSS_MB", "Total_Disk_MB"),
                    bucket_rows,
                )
            )
        return "\n".join(lines)
