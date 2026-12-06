# tools/mixins/metrics_forecast/mixin_metrics_forecaster.py

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.utils_execution import (
    compute_profile_required_h3_res6,
    compute_toi_required_h3_res6,
)
from core.utils.utils_stats import format_ascii_table

FORECAST_SCENARIOS: Tuple[str, ...] = (
    "full_rebuild",
    "gtfs_only",
    "osm_pbf_only",
    "overture_only",
)
VALID_SCENARIO_FILTERS: Tuple[str, ...] = ("all", *FORECAST_SCENARIOS)
TILES_HASH_GTFS_COUPLING_NOTE = (
    "[REG-VAL-11] h3_res6_v3 (osm_graph_hash decouples shared from profile): "
    "gtfs_only rebuilds transit+5% delta (~15% CacheRes6), overture_only runs ~12% ANTI JOIN delta, ISO=0 HTTP."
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

        metrics = summary["metrics"]
        gtfs_s = float(metrics["cost_gtfs_compile_s"]["median"])
        val_s = float(metrics["cost_valhalla_build_s"]["median"])
        cache_s = float(metrics["cost_cache_res6_s_per_tile"]["median"]) * float(n_tiles)
        overture_s = float(metrics["cost_overture_s"]["median"])
        iso_s = float(metrics["cost_iso_s_per_res6"]["median"]) * float(n_tiles)

        ram_etl_mb = float(metrics["max_rss_mb"]["max"])
        ram_val_mb = float(metrics["valhalla_max_rss_mb"]["max"])
        iso_disk_mb = float(metrics["iso_disk_mb_per_res6"]["median"]) * float(n_tiles)
        infra_disk_mb = float(metrics["infra_disk_mb_per_res6"]["median"]) * float(n_tiles)

        if scenario == "full_rebuild":
            comps = {"gtfs_s": gtfs_s, "valhalla_s": val_s, "cache_res6_s": cache_s, "overture_s": overture_s, "iso_s": iso_s}
            disk_mb = iso_disk_mb + infra_disk_mb
            invalidated = "GTFS+Valhalla.tar+CacheRes6(v3)+Overture(v3)+ISO(v3)"
            preserved = "NONE"
        elif scenario == "gtfs_only":
            comps = {"gtfs_s": gtfs_s, "valhalla_s": val_s, "cache_res6_s": cache_s * 0.15, "overture_s": 0.0, "iso_s": iso_s}
            disk_mb = iso_disk_mb + (infra_disk_mb * 0.15)
            invalidated = "GTFS+Valhalla.tar+ProfileCache(15%)+ISO(v3)"
            preserved = "Overture+SharedCache(85%)"
        elif scenario == "osm_pbf_only":
            comps = {"gtfs_s": 0.0, "valhalla_s": val_s, "cache_res6_s": cache_s, "overture_s": 0.0, "iso_s": iso_s}
            disk_mb = iso_disk_mb + infra_disk_mb
            invalidated = "Valhalla.tar+CacheRes6(v3)+ISO(v3)"
            preserved = "GTFS+Overture(v3)"
        else:
            comps = {"gtfs_s": 0.0, "valhalla_s": 0.0, "cache_res6_s": cache_s * 0.12, "overture_s": overture_s, "iso_s": iso_s}
            disk_mb = iso_disk_mb + (infra_disk_mb * 0.12)
            invalidated = "Overture(v3)+CacheDelta(12%)+ISO(v3)"
            preserved = "GTFS+Valhalla.tar+Cache(88%)"

        total_s = sum(comps.values())
        return {
            "scenario": scenario,
            "target_tiles": n_tiles,
            "total_s": round(total_s, 2),
            "total_h": round(total_s / 3600.0, 3),
            "ram_etl_mb": round(ram_etl_mb, 1),
            "ram_val_mb": round(ram_val_mb, 1),
            "disk_mb": round(disk_mb, 2),
            "invalidated": invalidated,
            "preserved": preserved,
            "components": {k: round(v, 2) for k, v in comps.items()},
        }

    @staticmethod
    def build_four_scenarios_matrix(
        target_tiles: int,
        summary: Mapping[str, Any],
        scenario_filter: str = "all",
    ) -> List[Dict[str, Any]]:
        norm_filter = str(scenario_filter).strip().lower()
        if norm_filter not in VALID_SCENARIO_FILTERS:
            raise ValueError(
                f"[TOOL-DEVEX-09] Invalid scenario_filter '{scenario_filter}': "
                f"expected one of {VALID_SCENARIO_FILTERS}."
            )
        rows = [
            MetricsForecasterMixin.estimate_scenario_costs(sc, target_tiles, summary)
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
    ) -> str:
        tiles_count = int(target_info["tiles_count"])
        density = float(summary["metrics"]["res12_per_res6_density"]["median"])
        est_res12 = int(round(float(tiles_count) * density))
        lines: List[str] = [
            "=== [TOOL-DEVEX-09] H3 RES 6 SCALING FORECAST (4 RENEWAL SCENARIOS) ===",
            f"Target: {target_info['scope_label']} | N={tiles_count} H3 Res 6 tiles | Est. h3_res12={est_res12:,}",
        ]
        table_rows: List[Tuple[str, ...]] = []
        for row in matrix:
            delta_label = (
                "BASELINE (0.0%)"
                if row["scenario"] == "full_rebuild"
                else f"{row['delta_vs_full_h']:+.2f}h ({row['delta_vs_full_pct']:+.1f}%)"
            )
            table_rows.append(
                (
                    str(row["scenario"]),
                    f"{row['total_h']:.2f}",
                    f"{row['total_s']:.1f}",
                    delta_label,
                    f"{row['ram_etl_mb']:.1f}",
                    f"{row['ram_val_mb']:.1f}",
                    f"{row['disk_mb']:.1f}",
                    str(row["invalidated"]),
                    str(row["preserved"]),
                )
            )
        lines.append(
            format_ascii_table(
                (
                    "Scenario",
                    "Total_h",
                    "Total_s",
                    "Delta_vs_Full_Rebuild",
                    "RAM_ETL_MB",
                    "RAM_Val_MB",
                    "Disk_MB",
                    "Invalidated",
                    "Preserved",
                ),
                table_rows,
            )
        )
        lines.append(f"Note: {TILES_HASH_GTFS_COUPLING_NOTE}")
        return "\n".join(lines)
