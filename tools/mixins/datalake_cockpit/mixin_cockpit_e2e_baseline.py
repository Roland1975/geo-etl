# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_baseline.py

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from config.settings import CONFIG
from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_indexer import CORRIDOR_FULL_TILES
from tools.mixins.metrics_forecast.mixin_metrics_cold_warm import COLD_COVERAGE_MIN_RATIO, PRIOR_KEY_MAP, MetricsColdWarmMixin

_INFRA_GTFS_WEIGHTS: Dict[str, float] = {"infra_audit_drop": 0.05, "infra_prep_gtfs": 0.15, "infra_build_transit_baseline": 0.80}
_INFRA_VALHALLA_WEIGHTS: Dict[str, float] = {"infra_build_valhalla_graph": 0.997, "infra_swap_and_healthcheck": 0.003}
_INFRA_TILE_PRIOR_KEYS: Dict[str, str] = {"infra_build_isochrones_res9": "prior_iso_shared_s_per_tile", "infra_build_transit_isochrones": "prior_iso_transit_s_per_tile", "infra_build_routing_pillars": "prior_pillars_s_per_tile", "infra_build_transit_probes": "prior_probes_s_per_tile"}


class CockpitE2eBaselineMixin:
    """[TOOL-DEVEX-12] [TOOL-DEVEX-09] [GLOBAL-ARC-25] [GLOBAL-ARC-31] Cold 25/25 forecast backfill & True E2E Baseline classifier."""

    @classmethod
    def resolve_cockpit_cold_priors(cls: Any, config: Mapping[str, Any]) -> Dict[str, float]:
        if all(fk in config for fk in PRIOR_KEY_MAP.values()):
            return MetricsColdWarmMixin.load_forecast_priors(config)
        return MetricsColdWarmMixin.load_forecast_priors(CONFIG)

    @classmethod
    def estimate_stage_cold_forecast(
        cls: Any, dag_n: str, stage_id: str, target_tiles: int, priors: Mapping[str, float], canon_counts: Mapping[str, int]
    ) -> float:
        tiles = max(1, int(target_tiles))
        if dag_n == "infra":
            if stage_id in _INFRA_GTFS_WEIGHTS:
                return _INFRA_GTFS_WEIGHTS[stage_id] * float(priors["prior_gtfs_compile_s"])
            if stage_id in _INFRA_VALHALLA_WEIGHTS:
                return _INFRA_VALHALLA_WEIGHTS[stage_id] * float(priors["prior_valhalla_build_s"])
            if stage_id in _INFRA_TILE_PRIOR_KEYS:
                return float(priors[_INFRA_TILE_PRIOR_KEYS[stage_id]]) * float(tiles)
            return 0.0
        if dag_n == "overture":
            return float(priors["prior_overture_s"]) / float(max(1, int(canon_counts.get("overture") or 9)))
        if dag_n == "iso":
            return (float(priors["prior_iso_s_per_tile"]) * float(tiles)) / float(max(1, int(canon_counts.get("iso") or 7)))
        return 0.0

    @classmethod
    def backfill_drop_ingestion_forecast(
        cls: Any, drop: Dict[str, Any], stage_order: Mapping[str, Sequence[Tuple[int, str]]], priors: Mapping[str, float]
    ) -> Dict[str, Any]:
        ing: Dict[str, Any] = drop["e2e_ingestion"]
        obs_stages: List[Dict[str, Any]] = list(ing.get("stages") or [])
        canon_counts = {d: len(stage_order[d]) for d in ("overture", "infra", "iso")}
        canon_total = sum(canon_counts.values())
        if not obs_stages:
            ing.update({"canonical_stages_total": canon_total, "observed_duration_s": 0.0, "observed_stages_count": 0, "forecast_stages_count": 0, "purged_stages_count": 0, "delta_backfilled_count": 0, "forecast_added_duration_s": 0.0})
            return ing

        obs_map = {(str(st["dag_name"]).lower(), str(st["stage_id"])): dict(st) for st in obs_stages}
        target_tiles = CORRIDOR_FULL_TILES
        new_stages: List[Dict[str, Any]] = []
        raw_durs: List[float] = []
        dag_raw_durs: Dict[str, float] = {"overture": 0.0, "infra": 0.0, "iso": 0.0}
        dag_tot_c: Dict[str, int] = {"overture": 0, "infra": 0, "iso": 0}
        dag_obs_c: Dict[str, int] = {"overture": 0, "infra": 0, "iso": 0}
        dag_fc_c: Dict[str, int] = {"overture": 0, "infra": 0, "iso": 0}
        obs_dur_total, obs_stages_c, fc_stages_c, purged_c, delta_c = 0.0, 0, 0, 0, 0

        for dag_n in ("overture", "infra", "iso"):
            canon_list = list(stage_order[dag_n])
            canon_ids = {sid for _, sid in canon_list}
            extra_obs = [(int(obs_map[(dag_n, sid)].get("stage_idx") or 999), sid) for dn, sid in sorted(obs_map.keys()) if dn == dag_n and sid not in canon_ids]
            for s_idx, sid in [*canon_list, *extra_obs]:
                fc_dur = max(0.0, cls.estimate_stage_cold_forecast(dag_n, sid, target_tiles, priors, canon_counts))
                if (dag_n, sid) not in obs_map:
                    tpm = round((float(target_tiles) * 60.0) / fc_dur, 2) if fc_dur > 0.0 else None
                    st_rec: Dict[str, Any] = {
                        "dag_name": dag_n, "stage_idx": s_idx, "stage_id": sid, "cost_bucket": f"{dag_n}_forecast", "source_run_id": "FORECAST_COLD", "on_disk": False,
                        "wall_duration_s": round(fc_dur, 2), "duration_pct": 0.0, "max_rss_mb": None, "valhalla_max_rss_mb": None, "temp_spill_mb": None, "output_rows": None, "output_size_mb": None,
                        "res6_tiles_count": target_tiles, "res6_tiles_computed": target_tiles if dag_n == "infra" else None, "tiles_per_min": tpm,
                        "cache_status": "PURGED (FORECAST)", "is_forecast": True, "forecast_reason": "PURGED", "observed_duration_s": None, "observed_cache_status": None,
                    }
                    dur_v, purged_c, fc_stages_c, dag_fc_c[dag_n] = fc_dur, purged_c + 1, fc_stages_c + 1, dag_fc_c[dag_n] + 1
                else:
                    st_rec = obs_map[(dag_n, sid)]
                    orig_dur, orig_cs = max(0.0, float(st_rec.get("wall_duration_s") or 0.0)), str(st_rec.get("cache_status") or "COMPUTE")
                    st_rec["observed_duration_s"], st_rec["observed_cache_status"] = round(orig_dur, 2), orig_cs
                    obs_dur_total, obs_stages_c, dag_obs_c[dag_n] = obs_dur_total + orig_dur, obs_stages_c + 1, dag_obs_c[dag_n] + 1
                    t_cnt, t_comp = int(st_rec.get("res6_tiles_count") or 0), st_rec.get("res6_tiles_computed")
                    if dag_n == "infra" and (orig_cs in ("DELTA", "WARM") or t_cnt < target_tiles or (t_comp is not None and float(t_comp) < float(target_tiles) * COLD_COVERAGE_MIN_RATIO)):
                        dur_v = fc_dur
                        st_rec.update({"is_forecast": True, "forecast_reason": orig_cs if orig_cs in ("DELTA", "WARM") else "PARTIAL", "cache_status": "FORECAST", "wall_duration_s": round(dur_v, 2), "tiles_per_min": round((float(target_tiles) * 60.0) / dur_v, 2) if dur_v > 0.0 else None})
                        delta_c, fc_stages_c, dag_fc_c[dag_n] = delta_c + 1, fc_stages_c + 1, dag_fc_c[dag_n] + 1
                    else:
                        dur_v, st_rec["is_forecast"], st_rec["forecast_reason"] = orig_dur, False, ""
                new_stages.append(st_rec); raw_durs.append(dur_v); dag_raw_durs[dag_n] += dur_v; dag_tot_c[dag_n] += 1

        total_raw = sum(raw_durs)
        by_dag: Dict[str, Dict[str, Any]] = {
            d: {"stages_count": dag_tot_c[d], "observed_stages_count": dag_obs_c[d], "forecast_stages_count": dag_fc_c[d], "duration_s": round(dag_raw_durs[d], 2), "duration_pct": 0.0}
            for d in ("overture", "infra", "iso")
        }
        if total_raw > 0.0 and new_stages:
            st_pcts = [round((d / total_raw) * 100.0, 2) for d in raw_durs]
            dom_st = max(range(len(raw_durs)), key=lambda i: raw_durs[i])
            st_pcts[dom_st] = round(st_pcts[dom_st] + round(100.0 - sum(st_pcts), 2), 2)
            for idx_s, pct_v in enumerate(st_pcts):
                new_stages[idx_s]["duration_pct"] = pct_v
            dag_pcts = {d: round((dag_raw_durs[d] / total_raw) * 100.0, 1) for d in ("overture", "infra", "iso")}
            dom_d = max(("overture", "infra", "iso"), key=lambda d: dag_raw_durs[d])
            dag_pcts[dom_d] = round(dag_pcts[dom_d] + round(100.0 - sum(dag_pcts.values()), 1), 1)
            for d in ("overture", "infra", "iso"):
                by_dag[d]["duration_pct"] = dag_pcts[d]

        ing.update({
            "total_duration_s": round(total_raw, 2), "stages_count": len(new_stages), "canonical_stages_total": canon_total,
            "observed_duration_s": round(obs_dur_total, 2), "observed_stages_count": obs_stages_c,
            "forecast_stages_count": fc_stages_c, "purged_stages_count": purged_c, "delta_backfilled_count": delta_c,
            "forecast_added_duration_s": round(total_raw - obs_dur_total, 2), "by_dag": by_dag, "stages": new_stages,
        })
        return ing

    @classmethod
    def classify_e2e_baselines_and_milestones(
        cls: Any, e2e_timeline: Dict[str, Any], by_run: Mapping[str, Mapping[str, Dict[str, Any]]],
        stage_order: Mapping[str, Sequence[Tuple[int, str]]], priors: Mapping[str, float],
    ) -> Dict[str, Any]:
        canon_counts = {d: len(stage_order[d]) for d in ("overture", "infra", "iso")}
        ov_idx_by_sid = {sid: s_idx for s_idx, sid in stage_order["overture"]}
        drops: List[Dict[str, Any]] = list(e2e_timeline.get("drops") or [])
        true_drops: List[Dict[str, Any]] = []
        tot_bl_runs, tot_ms_runs = 0, 0

        for drop in drops:
            drop_runs: List[Dict[str, Any]] = [dict(r) for r in (drop.get("runs") or [])]
            drop["runs"] = drop_runs
            chrono = sorted(drop_runs, key=lambda r: (str(r.get("ts_utc") or ""), str(r.get("run_id") or "")))
            ov_a: Optional[Mapping[str, Any]] = None
            inf_a: Optional[Mapping[str, Any]] = None
            iso_a: Optional[Mapping[str, Any]] = None
            for rec in chrono:
                if str(rec.get("status") or "").strip().upper() != "SUCCESS":
                    continue
                dn, rid, t_c, t_comp = str(rec.get("dag_name") or "").strip().lower(), str(rec.get("run_id") or "").strip(), int(rec.get("res6_tiles_count") or 0), rec.get("res6_tiles_computed")
                if ov_a is None and dn == "overture" and len(by_run.get(rid, {})) >= canon_counts["overture"]:
                    ov_a = rec
                elif inf_a is None and dn == "infra" and t_c >= CORRIDOR_FULL_TILES and t_comp is not None and float(t_comp) >= float(CORRIDOR_FULL_TILES) * COLD_COVERAGE_MIN_RATIO:
                    inf_a = rec
                elif iso_a is None and dn == "iso" and t_c >= CORRIDOR_FULL_TILES and len(by_run.get(rid, {})) >= canon_counts["iso"]:
                    iso_a = rec

            is_true = bool(ov_a and inf_a and iso_a)
            anchor_map = {"overture": str(ov_a["run_id"]) if ov_a else "", "infra": str(inf_a["run_id"]) if inf_a else "", "iso": str(iso_a["run_id"]) if iso_a else ""}
            anchor_ids, cur_s = {v for v in anchor_map.values() if v}, float((drop.get("e2e_ingestion") or {}).get("total_duration_s") or 0.0)
            base_s: Optional[float] = None
            delta_s: Optional[float] = None
            delta_pct: Optional[float] = None
            base_ts = ""
            if is_true:
                base_sum = sum(
                    max(0.0, float(by_run.get(anchor_map[dn], {})[sid]["wall_duration_s"]))
                    if (sid in by_run.get(anchor_map[dn], {}) and by_run.get(anchor_map[dn], {})[sid].get("wall_duration_s") is not None)
                    else max(0.0, cls.estimate_stage_cold_forecast(dn, sid, CORRIDOR_FULL_TILES, priors, canon_counts))
                    for dn in ("overture", "infra", "iso") for _, sid in stage_order[dn]
                )
                base_s, base_ts = round(base_sum, 2), max(str(a.get("ts_utc") or "") for a in (ov_a, inf_a, iso_a) if a is not None)
                if base_s > 0.0:
                    delta_s, delta_pct = round(cur_s - base_s, 2), round(((cur_s - base_s) / base_s) * 100.0, 2)

            runs_bl, runs_ms = 0, 0
            for r in drop_runs:
                rid, dn = str(r.get("run_id") or "").strip(), str(r.get("dag_name") or "").strip().lower()
                if is_true and rid in anchor_ids:
                    r["run_classification"], r["milestone_label"], runs_bl = "TRUE_E2E_BASELINE", "TRUE E2E BASELINE", runs_bl + 1
                    continue
                r["run_classification"], runs_ms = "INCREMENTAL_MILESTONE", runs_ms + 1
                sm_r, t_c, t_comp = by_run.get(rid, {}), int(r.get("res6_tiles_count") or 0), r.get("res6_tiles_computed")
                if dn == "overture":
                    k, n = len(sm_r), canon_counts["overture"]
                    r["milestone_label"] = f"OVERTURE S{ov_idx_by_sid.get(next(iter(sm_r.keys())), 0):02d} opt" if k == 1 else (f"OVERTURE {k}/{n}st partial" if 0 < k < n else "OVERTURE full replay")
                elif dn == "infra":
                    r["milestone_label"] = f"INFRA {t_c}t warm" if t_comp == 0 else (f"INFRA {int(t_comp)}t delta" if (t_c >= CORRIDOR_FULL_TILES and t_comp is not None and float(t_comp) < float(CORRIDOR_FULL_TILES) * COLD_COVERAGE_MIN_RATIO) else (f"INFRA {t_c}t partial" if t_c < CORRIDOR_FULL_TILES else "INFRA cold replay"))
                else:
                    toi = str(r.get("active_toi") or "").strip()
                    r["milestone_label"] = "ISO replay" if t_c >= CORRIDOR_FULL_TILES else f"ISO {toi or f'{t_c}t'} partial"

            tot_bl_runs, tot_ms_runs = tot_bl_runs + runs_bl, tot_ms_runs + runs_ms
            drop["e2e_baseline"] = {
                "classification": "TRUE_E2E_BASELINE" if is_true else "INCREMENTAL_MILESTONE",
                "is_true_e2e": is_true, "missing_pillars": [p for p, a in (("OVERTURE", ov_a), ("INFRA", inf_a), ("ISO", iso_a)) if a is None],
                "anchor_run_ids": anchor_map, "baseline_ts_utc": base_ts, "baseline_duration_s": base_s,
                "current_reconstructed_s": round(cur_s, 2), "delta_vs_baseline_s": delta_s, "delta_vs_baseline_pct": delta_pct,
                "prev_baseline_drop_key": "", "prev_baseline_date": "", "prev_baseline_duration_s": None,
                "inter_e2e_delta_s": None, "inter_e2e_delta_pct": None, "runs_baseline_count": runs_bl, "runs_milestone_count": runs_ms,
            }
            if is_true:
                true_drops.append(drop)

        true_drops.sort(key=lambda d: (str(d.get("drop_date") or ""), str(d["e2e_baseline"]["baseline_ts_utc"]), str(d.get("drop_key") or "")))
        for idx_t in range(1, len(true_drops)):
            prev_d, curr_d = true_drops[idx_t - 1], true_drops[idx_t]
            prev_b, curr_b = prev_d["e2e_baseline"], curr_d["e2e_baseline"]
            p_dur, c_dur = prev_b["baseline_duration_s"], curr_b["baseline_duration_s"]
            curr_b["prev_baseline_drop_key"], curr_b["prev_baseline_date"], curr_b["prev_baseline_duration_s"] = str(prev_d.get("drop_key") or ""), str(prev_d.get("drop_date") or ""), p_dur
            if p_dur is not None and c_dur is not None and p_dur > 0.0:
                i_delta = round(c_dur - p_dur, 2)
                curr_b["inter_e2e_delta_s"], curr_b["inter_e2e_delta_pct"] = i_delta, round((i_delta / p_dur) * 100.0, 2)

        act_d = next((d for d in drops if d.get("is_active")), None)
        act_b, act_i = ((act_d.get("e2e_baseline") or {}) if act_d else {}), ((act_d.get("e2e_ingestion") or {}) if act_d else {})
        e2e_timeline.setdefault("summary", {}).update({
            "true_e2e_baselines_count": len(true_drops), "incremental_milestone_drops_count": len(drops) - len(true_drops),
            "runs_baseline_count": tot_bl_runs, "runs_milestone_count": tot_ms_runs,
            "active_reconstructed_duration_s": act_i.get("total_duration_s"), "active_baseline_duration_s": act_b.get("baseline_duration_s"), "active_delta_vs_baseline_s": act_b.get("delta_vs_baseline_s"),
        })
        return e2e_timeline
