# tools/mixins/metrics_forecast/mixin_metrics_cold_warm.py

import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

VALID_CACHE_MODES: Tuple[str, ...] = ("cold", "warm")
INFRA_CACHE_STAGE_KEYS: Tuple[Tuple[str, str, str], ...] = (
    ("infra_build_isochrones_res9", "iso_shared", "prior_iso_shared_s_per_tile"),
    ("infra_build_transit_isochrones", "iso_transit", "prior_iso_transit_s_per_tile"),
    ("infra_build_routing_pillars", "pillars", "prior_pillars_s_per_tile"),
    ("infra_build_transit_probes", "probes", "prior_probes_s_per_tile"),
)
PRIOR_KEY_MAP: Dict[str, str] = {
    "prior_gtfs_compile_s": "metrics_forecast.prior_gtfs_compile_s",
    "prior_valhalla_build_s": "metrics_forecast.prior_valhalla_build_s",
    "prior_iso_shared_s_per_tile": "metrics_forecast.prior_iso_shared_s_per_tile",
    "prior_iso_transit_s_per_tile": "metrics_forecast.prior_iso_transit_s_per_tile",
    "prior_pillars_s_per_tile": "metrics_forecast.prior_pillars_s_per_tile",
    "prior_probes_s_per_tile": "metrics_forecast.prior_probes_s_per_tile",
    "prior_overture_s": "metrics_forecast.prior_overture_s",
    "prior_iso_s_per_tile": "metrics_forecast.prior_iso_s_per_tile",
}
COLD_COVERAGE_MIN_RATIO: float = 0.50
WARM_STAGE_RATIO_THRESHOLD: float = 0.20
WARM_FALLBACK_FACTOR: float = 0.12


class MetricsColdWarmMixin:
    """[TOOL-DEVEX-09] [GLOBAL-ARC-25] [REG-VAL-11] Stage-separated cold/warm unit cost calibration and SSOT fallback priors."""

    @staticmethod
    def load_forecast_priors(config: Mapping[str, Any]) -> Dict[str, float]:
        return {short_k: float(config[full_k]) for short_k, full_k in PRIOR_KEY_MAP.items()}

    @staticmethod
    def compute_stage_cold_warm_rates(
        run_rows: Sequence[Mapping[str, Any]], stage_rows: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        run_meta: Dict[str, Tuple[int, float]] = {}
        iso_obs: List[Dict[str, Any]] = []
        for row in run_rows:
            rid, scope, comp = str(row["run_id"]), int(row["res6_tiles_count"]), int(row["res6_tiles_computed"])
            denom = scope if scope > 0 else comp
            ratio = (float(comp) / float(scope)) if (scope > 0 and comp > 0) else 1.0
            run_meta[rid] = (denom, ratio)
            iso_rate = float(row["cost_iso_s_per_res6"])
            if iso_rate > 0.0 and scope > 0:
                iso_obs.append({"run_id": rid, "rate": round(iso_rate, 6), "weight": scope, "ratio": 1.0})

        stage_to_short = {sid: sk for sid, sk, _ in INFRA_CACHE_STAGE_KEYS}
        by_stage: Dict[str, List[Dict[str, Any]]] = {sk: [] for _, sk, _ in INFRA_CACHE_STAGE_KEYS}
        for st in stage_rows:
            sid, rid = str(st["stage_id"]).strip(), str(st["run_id"])
            if sid not in stage_to_short or rid not in run_meta:
                continue
            wall_s = float(st["wall_duration_s"])
            denom, ratio = run_meta[rid]
            if wall_s > 0.0 and denom > 0:
                by_stage[stage_to_short[sid]].append(
                    {"run_id": rid, "rate": round(wall_s / float(denom), 6), "weight": denom, "ratio": round(ratio, 6)}
                )

        result: Dict[str, Any] = {}
        for stage_id, short_k, _ in INFRA_CACHE_STAGE_KEYS:
            obs = by_stage[short_k]
            vals = [float(o["rate"]) for o in obs]
            result[short_k] = {
                "stage_id": stage_id, "samples": len(obs),
                "median": round(statistics.median(vals), 6) if vals else 0.0,
                "max": round(max(vals), 6) if vals else 0.0, "observations": obs,
            }
        result["iso"] = iso_obs
        return result

    @staticmethod
    def resolve_effective_unit_costs(
        summary: Mapping[str, Any], cache_mode: str = "cold", priors: Optional[Mapping[str, float]] = None
    ) -> Dict[str, Any]:
        norm_mode = str(cache_mode).strip().lower()
        if norm_mode not in VALID_CACHE_MODES:
            raise ValueError(f"[TOOL-DEVEX-09] Invalid cache_mode '{cache_mode}': expected one of {VALID_CACHE_MODES}.")

        metrics = summary["metrics"]
        stage_uc = summary["stage_unit_costs"] if "stage_unit_costs" in summary else {}
        rates: Dict[str, float] = {}
        sources: Dict[str, str] = {}

        for out_k, met_k, prior_k in (
            ("gtfs_s", "cost_gtfs_compile_s", "prior_gtfs_compile_s"),
            ("valhalla_s", "cost_valhalla_build_s", "prior_valhalla_build_s"),
            ("overture_s", "cost_overture_s", "prior_overture_s"),
        ):
            st = metrics[met_k]
            if int(st["samples"]) > 0:
                rates[out_k], sources[out_k] = float(st["max"] if norm_mode == "cold" else st["median"]), f"empirical_{norm_mode}"
            elif priors is not None:
                rates[out_k], sources[out_k] = float(priors[prior_k]), "prior"
            else:
                rates[out_k], sources[out_k] = 0.0, "zero"

        for _, short_k, prior_k in INFRA_CACHE_STAGE_KEYS:
            obs_list = list(stage_uc[short_k]["observations"]) if short_k in stage_uc else []
            prior_val = float(priors[prior_k]) if priors is not None else None
            cold_obs = [o for o in obs_list if float(o["ratio"]) >= COLD_COVERAGE_MIN_RATIO and (prior_val is None or float(o["rate"]) >= WARM_STAGE_RATIO_THRESHOLD * prior_val)]
            warm_obs = [o for o in obs_list if float(o["ratio"]) < COLD_COVERAGE_MIN_RATIO or (prior_val is not None and float(o["rate"]) < WARM_STAGE_RATIO_THRESHOLD * prior_val)]
            rate_k = f"{short_k}_s_per_tile"
            if norm_mode == "cold":
                if cold_obs:
                    ordered = sorted(cold_obs, key=lambda o: float(o["rate"]))
                    tot_w, cum_w, chosen = sum(float(o["weight"]) for o in ordered), 0.0, float(ordered[-1]["rate"])
                    for obs in ordered:
                        cum_w += float(obs["weight"])
                        if tot_w > 0.0 and (cum_w / tot_w) >= 0.90:
                            chosen = float(obs["rate"])
                            break
                    rates[rate_k], sources[rate_k] = chosen, "empirical_cold"
                elif prior_val is not None:
                    rates[rate_k], sources[rate_k] = prior_val, "prior"
                else:
                    rates[rate_k], sources[rate_k] = 0.0, "zero"
            elif warm_obs:
                rates[rate_k], sources[rate_k] = float(statistics.median(float(o["rate"]) for o in warm_obs)), "empirical_warm"
            elif cold_obs:
                rates[rate_k], sources[rate_k] = float(statistics.median(float(o["rate"]) for o in cold_obs)) * WARM_FALLBACK_FACTOR, "warm_factor"
            elif prior_val is not None:
                rates[rate_k], sources[rate_k] = prior_val * WARM_FALLBACK_FACTOR, "prior_warm"
            else:
                rates[rate_k], sources[rate_k] = 0.0, "zero"

        iso_obs = list(stage_uc["iso"]) if "iso" in stage_uc else []
        if iso_obs:
            if norm_mode == "cold":
                ordered_iso = sorted(iso_obs, key=lambda o: float(o["rate"]))
                tot_w, cum_w, chosen_iso = sum(float(o["weight"]) for o in ordered_iso), 0.0, float(ordered_iso[-1]["rate"])
                for obs in ordered_iso:
                    cum_w += float(obs["weight"])
                    if tot_w > 0.0 and (cum_w / tot_w) >= 0.90:
                        chosen_iso = float(obs["rate"])
                        break
                rates["iso_s_per_tile"] = chosen_iso
            else:
                rates["iso_s_per_tile"] = float(statistics.median(float(o["rate"]) for o in iso_obs))
            sources["iso_s_per_tile"] = f"empirical_{norm_mode}"
        elif int(metrics["cost_iso_s_per_res6"]["samples"]) > 0:
            rates["iso_s_per_tile"], sources["iso_s_per_tile"] = float(metrics["cost_iso_s_per_res6"]["max" if norm_mode == "cold" else "median"]), f"empirical_{norm_mode}"
        elif priors is not None:
            rates["iso_s_per_tile"], sources["iso_s_per_tile"] = float(priors["prior_iso_s_per_tile"]), "prior"
        else:
            rates["iso_s_per_tile"], sources["iso_s_per_tile"] = 0.0, "zero"

        return {"cache_mode": norm_mode, "rates": rates, "sources": sources, "priors_used": [k for k, src in sources.items() if src.startswith("prior")]}

    @staticmethod
    def build_stage_separated_components(
        scenario: str, target_tiles: int, eff: Mapping[str, Any], iso_disk_mb: float, infra_disk_mb: float
    ) -> Tuple[Dict[str, float], Dict[str, float], float, str, str]:
        n_f, rates = float(target_tiles), eff["rates"]
        gtfs_s, val_s, overture_s = float(rates["gtfs_s"]), float(rates["valhalla_s"]), float(rates["overture_s"])
        iso_s = float(rates["iso_s_per_tile"]) * n_f
        s40_s, s45_s = float(rates["iso_shared_s_per_tile"]) * n_f, float(rates["iso_transit_s_per_tile"]) * n_f
        s50_s, s55_s = float(rates["pillars_s_per_tile"]) * n_f, float(rates["probes_s_per_tile"]) * n_f

        if scenario == "full_rebuild":
            st = {"iso_shared_s": s40_s, "iso_transit_s": s45_s, "pillars_s": s50_s, "probes_s": s55_s}
            return {"gtfs_s": gtfs_s, "valhalla_s": val_s, "cache_res6_s": sum(st.values()), "overture_s": overture_s, "iso_s": iso_s}, st, iso_disk_mb + infra_disk_mb, "GTFS+Valhalla.tar+CacheRes6(v3)+Overture(v3)+ISO(v3)", "NONE"
        if scenario == "gtfs_only":
            st = {"iso_shared_s": 0.0, "iso_transit_s": s45_s, "pillars_s": s50_s * 0.05, "probes_s": s55_s}
            return {"gtfs_s": gtfs_s, "valhalla_s": val_s, "cache_res6_s": sum(st.values()), "overture_s": 0.0, "iso_s": iso_s}, st, iso_disk_mb + (infra_disk_mb * 0.15), "GTFS+Valhalla.tar+S45+S55+5%S50+ISO(v3)", "Overture+S40(100%)+S50(95%)"
        if scenario == "osm_pbf_only":
            st = {"iso_shared_s": s40_s, "iso_transit_s": s45_s, "pillars_s": s50_s, "probes_s": s55_s}
            return {"gtfs_s": 0.0, "valhalla_s": val_s, "cache_res6_s": sum(st.values()), "overture_s": 0.0, "iso_s": iso_s}, st, iso_disk_mb + infra_disk_mb, "Valhalla.tar+CacheRes6(v3)+ISO(v3)", "GTFS+Overture(v3)"
        st = {"iso_shared_s": 0.0, "iso_transit_s": 0.0, "pillars_s": s50_s * 0.12, "probes_s": s55_s * 0.12}
        return {"gtfs_s": 0.0, "valhalla_s": 0.0, "cache_res6_s": sum(st.values()), "overture_s": overture_s, "iso_s": iso_s}, st, iso_disk_mb + (infra_disk_mb * 0.12), "Overture(v3)+12%(S50+S55)+ISO(v3)", "GTFS+Valhalla+S40+S45+88%(S50+S55)"
