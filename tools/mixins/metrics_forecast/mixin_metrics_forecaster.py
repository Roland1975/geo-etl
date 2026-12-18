# tools/mixins/metrics_forecast/mixin_metrics_forecaster.py

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.utils_execution import (
    compute_profile_required_h3_res6,
    compute_toi_required_h3_res6,
)
from core.utils.utils_stats import format_ascii_table
from tools.mixins.metrics_forecast.mixin_metrics_cold_warm import MetricsColdWarmMixin

FORECAST_SCENARIOS: Tuple[str, ...] = (
    "full_rebuild",
    "gtfs_only",
    "osm_pbf_only",
    "overture_only",
)
VALID_SCENARIO_FILTERS: Tuple[str, ...] = ("all", *FORECAST_SCENARIOS)
OPS_TIMEOUT_QA_MULTIPLIER: float = 1.35
OPS_TIMEOUT_GUARD_RATIO: float = 0.60
DEFAULT_BATCH_MAX_TIMEOUT_SEC: float = 43200.0
TILES_HASH_GTFS_COUPLING_NOTE = (
    "[REG-VAL-11] h3_res6_v3 (osm_graph_hash decouples shared from profile): "
    "gtfs_only rebuilds S45+S55+5%S50 (S40 preserved), overture_only runs 12% S50/S55 delta (S40/S45 preserved), ISO=0 HTTP."
)


class MetricsForecasterMixin:
    """[TOOL-DEVEX-09] [REG-VAL-11] Extrapolates wall time, RAM, and disk across N H3 Res 6 tiles and 4 renewal scenarios."""

    @staticmethod
    def resolve_forecast_target_tiles(
        config: Mapping[str, Any],
        profile_override: Optional[str] = None,
        toi_override: Optional[str] = None,
        tiles_override: Optional[int] = None,
    ) -> Dict[str, Any]:
        active_profile = str(config["global.active_gtfs_profile"]).strip().strip('"').strip("'")
        prof_clean = str(profile_override).strip() if profile_override is not None and str(profile_override).strip() else None
        toi_clean = str(toi_override).strip() if toi_override is not None and str(toi_override).strip() else ""

        if tiles_override is not None:
            n_tiles = int(tiles_override)
            if n_tiles <= 0:
                raise ValueError(
                    f"[TOOL-DEVEX-09] --tiles must be a positive integer, got {tiles_override}."
                )
            return {
                "tiles_count": n_tiles,
                "scope_kind": "explicit_tiles",
                "scope_label": f"explicit_tiles({n_tiles})",
                "profile_id": prof_clean if prof_clean is not None else active_profile,
                "toi_slug": toi_clean,
            }

        if toi_clean:
            tiles = compute_toi_required_h3_res6(config, toi_slug=toi_clean, profile_id_override=prof_clean)
            return {
                "tiles_count": len(tiles),
                "scope_kind": "toi",
                "scope_label": f"toi={toi_clean}",
                "profile_id": prof_clean if prof_clean is not None else active_profile,
                "toi_slug": toi_clean,
            }

        eff_profile = prof_clean if prof_clean is not None else active_profile
        tiles = compute_profile_required_h3_res6(config, profile_id_override=prof_clean)
        return {
            "tiles_count": len(tiles),
            "scope_kind": "profile",
            "scope_label": f"profile={eff_profile}",
            "profile_id": eff_profile,
            "toi_slug": "",
        }

    @staticmethod
    def estimate_scenario_costs(
        scenario: str,
        target_tiles: int,
        summary: Mapping[str, Any],
        cache_mode: str = "cold",
        priors: Optional[Mapping[str, float]] = None,
        max_timeout_sec: float = DEFAULT_BATCH_MAX_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        if scenario not in FORECAST_SCENARIOS:
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid forecast scenario '{scenario}': expected one of {FORECAST_SCENARIOS}."
            )
        n_tiles = int(target_tiles)
        if n_tiles <= 0:
            raise ValueError(
                f"[TOOL-DEVEX-09] target_tiles must be a positive integer, got {target_tiles}."
            )
        max_t = float(max_timeout_sec)
        if max_t <= 0.0:
            raise ValueError(f"[TOOL-DEVEX-09] [GLOBAL-ARC-27] max_timeout_sec must be > 0, got {max_timeout_sec}.")

        metrics = summary["metrics"]
        eff = MetricsColdWarmMixin.resolve_effective_unit_costs(summary, cache_mode=cache_mode, priors=priors)
        ram_etl_mb = float(metrics["max_rss_mb"]["max"])
        ram_val_mb = float(metrics["valhalla_max_rss_mb"]["max"])
        iso_disk_mb = float(metrics["iso_disk_mb_per_res6"]["median"]) * float(n_tiles)
        infra_disk_mb = float(metrics["infra_disk_mb_per_res6"]["median"]) * float(n_tiles)
        comps, stage_comps, disk_mb, invalidated, preserved = MetricsColdWarmMixin.build_stage_separated_components(
            scenario, n_tiles, eff, iso_disk_mb, infra_disk_mb
        )
        total_s = sum(comps.values())
        qa_total_s = round(total_s * OPS_TIMEOUT_QA_MULTIPLIER, 2)
        qa_total_h = round(qa_total_s / 3600.0, 3)
        guard_limit_s = round(max_t * OPS_TIMEOUT_GUARD_RATIO, 2)
        verdict = "OK" if qa_total_s <= guard_limit_s else "SPLIT_REQUIRED"
        return {
            "scenario": scenario, "target_tiles": n_tiles, "cache_mode": str(eff["cache_mode"]),
            "total_s": round(total_s, 2), "total_h": round(total_s / 3600.0, 3),
            "qa_total_s": qa_total_s, "qa_total_h": qa_total_h,
            "timeout_guard_limit_s": guard_limit_s, "timeout_guard_verdict": verdict,
            "ram_etl_mb": round(ram_etl_mb, 1), "ram_val_mb": round(ram_val_mb, 1), "disk_mb": round(disk_mb, 2),
            "invalidated": invalidated, "preserved": preserved,
            "components": {k: round(v, 2) for k, v in comps.items()},
            "stage_components": {k: round(v, 2) for k, v in stage_comps.items()},
            "sources": dict(eff["sources"]), "priors_used": list(eff["priors_used"]),
        }

    @staticmethod
    def build_four_scenarios_matrix(
        target_tiles: int,
        summary: Mapping[str, Any],
        scenario_filter: str = "all",
        cache_mode: str = "cold",
        priors: Optional[Mapping[str, float]] = None,
        max_timeout_sec: float = DEFAULT_BATCH_MAX_TIMEOUT_SEC,
    ) -> List[Dict[str, Any]]:
        norm_filter = str(scenario_filter).strip().lower()
        if norm_filter not in VALID_SCENARIO_FILTERS:
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid scenario_filter '{scenario_filter}': "
                f"expected one of {VALID_SCENARIO_FILTERS}."
            )
        rows = [
            MetricsForecasterMixin.estimate_scenario_costs(sc, target_tiles, summary, cache_mode=cache_mode, priors=priors, max_timeout_sec=max_timeout_sec)
            for sc in FORECAST_SCENARIOS
        ]
        full_s = float(rows[0]["total_s"])
        for row in rows:
            delta_s = float(row["total_s"]) - full_s
            row["delta_vs_full_s"] = round(delta_s, 2)
            row["delta_vs_full_h"] = round(delta_s / 3600.0, 3)
            row["delta_vs_full_pct"] = round((delta_s / full_s) * 100.0, 1) if full_s > 0.0 else 0.0
        if norm_filter != "all":
            return [r for r in rows if r["scenario"] == norm_filter]
        return rows

    @staticmethod
    def render_metrics_forecast(
        target_info: Mapping[str, Any],
        matrix: Sequence[Mapping[str, Any]],
        summary: Mapping[str, Any],
        cache_mode: str = "cold",
        max_timeout_sec: Optional[float] = None,
    ) -> str:
        tiles_count = int(target_info["tiles_count"])
        density = float(summary["metrics"]["res12_per_res6_density"]["median"])
        est_res12 = int(round(float(tiles_count) * density))
        priors_used = list(matrix[0]["priors_used"]) if matrix and "priors_used" in matrix[0] else []
        prior_tag = f" | PriorsFallback={len(priors_used)} ({','.join(priors_used)})" if priors_used else ""
        if max_timeout_sec is not None:
            max_t, limit_s = float(max_timeout_sec), round(float(max_timeout_sec) * OPS_TIMEOUT_GUARD_RATIO, 2)
        elif matrix and "timeout_guard_limit_s" in matrix[0]:
            limit_s = float(matrix[0]["timeout_guard_limit_s"])
            max_t = round(limit_s / OPS_TIMEOUT_GUARD_RATIO, 2)
        else:
            max_t, limit_s = DEFAULT_BATCH_MAX_TIMEOUT_SEC, round(DEFAULT_BATCH_MAX_TIMEOUT_SEC * OPS_TIMEOUT_GUARD_RATIO, 2)
        lines: List[str] = [
            "=== [TOOL-DEVEX-09] H3 RES 6 SCALING FORECAST (4 RENEWAL SCENARIOS) ===",
            f"Target: {target_info['scope_label']} | N={tiles_count} H3 Res 6 tiles | Est. h3_res12={est_res12:,} | CacheMode={cache_mode}{prior_tag}",
        ]
        table_rows: List[Tuple[str, ...]] = []
        for row in matrix:
            delta_label = (
                "BASELINE (0.0%)"
                if row["scenario"] == "full_rebuild"
                else f"{row['delta_vs_full_h']:+.2f}h ({row['delta_vs_full_pct']:+.1f}%)"
            )
            ops_guard = f"{row['timeout_guard_verdict']} ({row['qa_total_h']:.2f}h)"
            table_rows.append((
                str(row["scenario"]), f"{row['total_h']:.2f}", f"{row['total_s']:.1f}", delta_label, ops_guard,
                f"{row['ram_etl_mb']:.1f}", f"{row['ram_val_mb']:.1f}", f"{row['disk_mb']:.1f}",
                str(row["invalidated"]), str(row["preserved"]),
            ))
        lines.append(format_ascii_table(
            ("Scenario", "Total_h", "Total_s", "Delta_vs_Full_Rebuild", "Ops_Guard", "RAM_ETL_MB", "RAM_Val_MB", "Disk_MB", "Invalidated", "Preserved"),
            table_rows,
        ))
        guard_summary = ", ".join(f"{r['scenario']}={r['timeout_guard_verdict']}({r['qa_total_h']:.2f}h)" for r in matrix)
        lines.append(f"[OPS-TIMEOUT-GUARD] limit={limit_s:.0f}s ({limit_s / 3600.0:.2f}h = 60% of {max_t:.0f}s, QA=1.35x): {guard_summary}")
        lines.append(f"Note: {TILES_HASH_GTFS_COUPLING_NOTE}")
        return "\n".join(lines)
