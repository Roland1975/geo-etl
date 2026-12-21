# tools/mixins/live_status/mixin_eta_and_renderer.py
"""[TOOL-DEVEX-09] & [TOOL-DEVEX-16] Stage weight calibration, progress/ETA engine & compact <=16L/2KB renderer."""

from typing import Any, Dict, List, Mapping, Optional, Sequence

from core.utils.utils_execution import compute_toi_required_h3_res6
from tools.mixins.metrics_forecast.mixin_metrics_cold_warm import COLD_COVERAGE_MIN_RATIO, WARM_FALLBACK_FACTOR, MetricsColdWarmMixin

_INFRA_CACHE_STAGES = frozenset({"infra_build_isochrones_res9", "infra_build_transit_isochrones", "infra_build_routing_pillars", "infra_build_transit_probes"})
_INFRA_PRIORS: Dict[str, str] = {
    "infra_prep_gtfs": "prior_gtfs_compile_s", "infra_build_transit_baseline": "prior_gtfs_compile_s", "infra_build_valhalla_graph": "prior_valhalla_build_s", "infra_swap_and_healthcheck": "prior_gtfs_compile_s",
    "infra_build_isochrones_res9": "prior_iso_shared_s_per_tile", "infra_build_transit_isochrones": "prior_iso_transit_s_per_tile", "infra_build_routing_pillars": "prior_pillars_s_per_tile", "infra_build_transit_probes": "prior_probes_s_per_tile",
}
_PER_TILE_KEYS = frozenset({"prior_iso_shared_s_per_tile", "prior_iso_transit_s_per_tile", "prior_pillars_s_per_tile", "prior_probes_s_per_tile", "prior_iso_s_per_tile"})
DEFAULT_HEAL_PRIORS_S: Dict[str, float] = {"run": 300.0, "qa": 120.0, "spawn": 120.0, "om_lint": 120.0}
SHORT_LOT_PHASE_WEIGHTS: Dict[str, float] = {"INV": 0.35, "RUN": 0.55, "QA": 0.10}
MAX_COMPACT_LINES: int = 16
MAX_COMPACT_BYTES: int = 2048


class EtaAndRendererMixin:
    """[TOOL-DEVEX-09] [TOOL-DEVEX-16] Computes weighted progress/ETA (ETL, E2E, short lot, heal/AR) & compact display."""

    @staticmethod
    def estimate_stage_and_dag_weights(dag_name: str, active_stages: Sequence[str], active_toi: str, config: Mapping[str, Any], hist_medians: Mapping[str, Any], infra_cache_mode: Optional[str] = None) -> Dict[str, Any]:
        """Resolves per-stage duration weights (seconds) from cold/warm stage_metrics medians & SSOT [metrics_forecast] priors."""
        priors, n_tiles = MetricsColdWarmMixin.load_forecast_priors(config), 1
        if active_toi:
            try:
                tiles = compute_toi_required_h3_res6(config, toi_slug=active_toi)
                n_tiles = len(tiles) if tiles else 1
            except (FileNotFoundError, KeyError, ValueError, OSError):
                n_tiles = 1
        by_dts, by_dts_cold, by_dts_warm = hist_medians.get("by_dag_toi_stage") or {}, hist_medians.get("by_dag_toi_stage_cold") or {}, hist_medians.get("by_dag_toi_stage_warm") or {}
        has_warm_map, by_s, n_stg = ("by_dag_toi_stage_warm" in hist_medians), (hist_medians.get("by_stage") or {}), max(1, len(active_stages))
        weights: Dict[str, float] = {}
        for sid in active_stages:
            sid_l = str(sid).strip().lower()
            k3 = (dag_name, active_toi, sid_l)
            if dag_name == "infra" and sid_l in _INFRA_CACHE_STAGES and infra_cache_mode in ("cold", "warm"):
                prior_s = max(1.0, round(float(priors[_INFRA_PRIORS[sid_l]]) * float(n_tiles), 2))
                weights[sid_l] = (max(1.0, float(by_dts_cold[k3])) if k3 in by_dts_cold else prior_s) if infra_cache_mode == "cold" else (max(1.0, float(by_dts_warm[k3])) if k3 in by_dts_warm else (max(1.0, float(by_dts[k3])) if ((not has_warm_map) and k3 in by_dts) else max(1.0, round(prior_s * WARM_FALLBACK_FACTOR, 2))))
            elif k3 in by_dts:
                weights[sid_l] = max(1.0, float(by_dts[k3]))
            elif dag_name == "infra" and sid_l in _INFRA_PRIORS:
                pk = _INFRA_PRIORS[sid_l]
                weights[sid_l] = max(1.0, round(float(priors[pk]) * (float(n_tiles) if pk in _PER_TILE_KEYS else 1.0), 2))
            elif dag_name == "overture":
                weights[sid_l] = max(1.0, round(float(priors["prior_overture_s"]) / float(n_stg), 2))
            elif dag_name == "iso":
                weights[sid_l] = max(1.0, round((float(priors["prior_iso_s_per_tile"]) * float(n_tiles)) / float(n_stg), 2))
            elif sid_l in by_s:
                weights[sid_l] = max(1.0, float(by_s[sid_l]))
            else:
                weights[sid_l] = 30.0
        return {"weights": weights, "total_weight_s": round(sum(weights.values()), 2), "n_tiles": n_tiles, "priors": priors}

    @staticmethod
    def compute_progress_and_eta(batch_info: Mapping[str, Any], dev_info: Mapping[str, Any], e2e_plan: Optional[Mapping[str, Any]], etl_info: Optional[Mapping[str, Any]], config: Mapping[str, Any], hist_medians: Mapping[str, Any]) -> Dict[str, Any]:
        """Computes global/active progress %, ETA, badges & plan status items across ETL, E2E, short lot & deviations."""
        priors = MetricsColdWarmMixin.load_forecast_priors(config)
        h_act, ar_act, sp_act = bool(dev_info.get("heal_active")), bool(dev_info.get("auto_resume_active")), bool(dev_info.get("spawn_active"))
        h_to, comp_h, h_el, h_ph = float(dev_info.get("heal_timeout_s") or 900.0), float(dev_info.get("completed_heal_s") or 0.0), float(dev_info.get("heal_elapsed_s") or 0.0), str(dev_info.get("heal_phase") or "run")
        prior_h = min(h_to, float(DEFAULT_HEAL_PRIORS_S.get(h_ph, 120.0)))
        w_heal_dyn, rem_h = comp_h + (min(h_to, max(h_el, prior_h)) if h_act else 0.0), (max(0.0, prior_h - h_el) if h_act else 0.0)
        has_b = bool(batch_info.get("found"))
        st_u = str(((batch_info.get("active_step") if has_b else None) or {}).get("status") or batch_info.get("queue_status") or "").upper()
        cap_99 = h_act or ar_act or sp_act or (bool(batch_info.get("batch_pid_alive")) and st_u == "DONE")
        ar_ph = "run" if "RUN" in st_u else ("inv" if "INV" in st_u else "qa")
        badge = f"[RUNNING_HEAL | HEAL #{dev_info['heal_attempt']}/{dev_info['heal_max']} | phase={h_ph}]" if h_act else (f"[RUNNING_AUTO_RESUME | AR #{dev_info['auto_resume_attempt']}/{dev_info['auto_resume_max']} | phase={ar_ph}]" if ar_act else ("[RUNNING_SPAWN | phase=spawn]" if sp_act else ""))

        w_plan, w_done, eta_s, inf_mode = 0.0, 0.0, None, None
        plan_items: List[Dict[str, str]] = []
        sub_items: List[Dict[str, str]] = []
        if etl_info is not None:
            dag_n, toi_n = str(etl_info["dag_name"]), str(etl_info.get("active_toi") or (e2e_plan or {}).get("toi") or "")
            st_map: Dict[str, str] = {str(k).strip().lower(): str(v) for k, v in (etl_info.get("stage_status") or {}).items()}
            act_stgs = [str(s).strip().lower() for s in (etl_info.get("active_stages") or list(st_map.keys())) if str(s).strip()]
            term_st = str(etl_info.get("terminal_status") or "").strip().upper()
            act_sid, p_done, p_tot, stg_el = str(etl_info.get("active_stage") or "").strip().lower(), int(etl_info.get("progress_done") or 0), int(etl_info.get("progress_total") or 0), float(etl_info.get("stage_elapsed_s") or 0.0)
            if dag_n == "infra":
                exp_m = str(etl_info.get("infra_cache_mode") or "").strip().lower()
                if exp_m in ("cold", "warm"):
                    inf_mode = exp_m
                else:
                    n_tiles_live = 1
                    try:
                        n_tiles_live = len(compute_toi_required_h3_res6(config, toi_slug=toi_n)) or 1 if toi_n else 1
                    except (FileNotFoundError, KeyError, ValueError, OSError):
                        n_tiles_live = 1
                    iso_vol = max(int(etl_info.get("iso_tiles_live") or 0), p_tot if act_sid in ("infra_build_isochrones_res9", "infra_build_transit_isochrones") else 0)
                    w_tot = int(etl_info.get("wave_total") or 0)
                    w_r6 = (int(etl_info.get("wave_r6_size") or 0) or int(config["infra_build_routing_pillars.h3_res6_wave_size"])) if w_tot > 0 else 0
                    by_w: Mapping[Any, float] = hist_medians.get("by_dag_toi_stage_warm") or {}
                    el_chk = {str(k).strip().lower(): float(v or 0.0) for k, v in (etl_info.get("stage_max_elapsed") or {}).items()}
                    if act_sid:
                        el_chk[act_sid] = max(el_chk.get(act_sid, 0.0), stg_el)
                    sig_dur = any(s in _INFRA_CACHE_STAGES and float(by_w.get(("infra", toi_n, s)) or 0.0) > 0.0 and el > 2.0 * float(by_w[("infra", toi_n, s)]) for s, el in el_chk.items())
                    is_cold = bool(etl_info.get("force_rebuild")) or (iso_vol > 0 and float(iso_vol) >= COLD_COVERAGE_MIN_RATIO * float(n_tiles_live)) or (w_tot > 0 and float(w_tot * w_r6) >= COLD_COVERAGE_MIN_RATIO * float(n_tiles_live)) or sig_dur
                    inf_mode = "cold" if is_cold else "warm"
            w_res = EtaAndRendererMixin.estimate_stage_and_dag_weights(dag_n, act_stgs, toi_n, config, hist_medians, infra_cache_mode=inf_mode)
            w_map, n_tiles, stg_frac, etl_done = w_res["weights"], int(w_res["n_tiles"]), etl_info.get("stage_progress_frac"), 0.0
            for sid in act_stgs:
                raw_st = st_map.get(sid, "PEND")
                st = "OK" if (term_st == "FINISHED" and raw_st in ("PEND", "RUN")) else raw_st
                sub_items.append({"name": sid, "status": st})
                if st == "OK":
                    etl_done += w_map[sid]
                elif sid == act_sid or st == "RUN":
                    cap_el = 0.02 if sid in ("infra_build_routing_pillars", "infra_build_transit_probes") else 0.95
                    etl_done += w_map[sid] * (min(1.0, max(0.0, float(stg_frac))) if stg_frac is not None else (min(1.0, float(p_done) / float(p_tot)) if p_tot > 0 else min(cap_el, stg_el / max(1.0, w_map[sid]))))
            etl_tot = max(1.0, sum(w_map.values()))
            all_sub_ok = bool(sub_items) and all(it["status"] == "OK" for it in sub_items)
            if term_st == "FINISHED" or all_sub_ok:
                etl_done = etl_tot
            if e2e_plan and e2e_plan.get("phases"):
                mw = {
                    "OVERTURE": float(priors["prior_overture_s"]), "INFRA_0_30": float(priors["prior_gtfs_compile_s"]) + float(priors["prior_valhalla_build_s"]),
                    "INFRA_40_55": (float(priors["prior_iso_shared_s_per_tile"]) + float(priors["prior_iso_transit_s_per_tile"]) + float(priors["prior_pillars_s_per_tile"]) + float(priors["prior_probes_s_per_tile"])) * float(n_tiles),
                    "ISO": float(priors["prior_iso_s_per_tile"]) * float(n_tiles), "EXPORTS": max(30.0, float((hist_medians.get("by_dag_toi_total") or {}).get(("exports", toi_n), 120.0))),
                }
                cur_m = "OVERTURE" if dag_n == "overture" else ("ISO" if dag_n == "iso" else ("EXPORTS" if dag_n == "exports" else ("INFRA_40_55" if any("iso" in s or "pillar" in s or "probe" in s for s in act_stgs) else "INFRA_0_30")))
                if cur_m == "INFRA_40_55" and inf_mode == "warm":
                    mw["INFRA_40_55"] = etl_tot
                seen = False
                for ph in e2e_plan["phases"]:
                    pw = max(1.0, mw.get(ph, 60.0))
                    w_plan += pw
                    if ph == cur_m:
                        seen, st_ph, dw = True, ("OK" if (term_st == "FINISHED" or all_sub_ok) else "RUN"), pw * min(1.0, etl_done / etl_tot)
                    else:
                        st_ph, dw = ("OK", pw) if not seen else ("PEND", 0.0)
                    plan_items.append({"name": ph, "status": st_ph})
                    w_done += dw
            else:
                w_plan, w_done, plan_items = etl_tot, etl_done, list(sub_items)
            eta_s = max(0.0, w_plan - w_done) + rem_h
        elif has_b:
            mode, om_t = str(batch_info.get("mode") or "WRITE_COMMIT").upper(), str(batch_info.get("om_type") or "om-write")
            hist_om = float((batch_info.get("hist_medians_by_om") or {}).get(om_t, 0.0))
            ph_def = [("INV", 1.0)] if mode.startswith("READ_ONLY") else [("INV", SHORT_LOT_PHASE_WEIGHTS["INV"]), ("RUN", SHORT_LOT_PHASE_WEIGHTS["RUN"]), ("QA", SHORT_LOT_PHASE_WEIGHTS["QA"])]
            w_plan, is_run_ph = (hist_om if hist_om > 0.0 else 100.0), (("RUN" in st_u) and ("INV" not in st_u) and ("QA" not in st_u))
            for pn, pf in ph_def:
                if (st_u == "DONE" and not (h_act or sp_act)) or (pn == "INV" and (is_run_ph or "QA" in st_u or st_u == "DONE")) or (pn == "RUN" and ("QA" in st_u or st_u == "DONE")):
                    sp, df = "OK", 1.0
                elif (pn == "INV" and "INV" in st_u) or (pn == "RUN" and is_run_ph) or (pn == "QA" and ("QA" in st_u or h_ph == "qa")):
                    sp, df = "RUN", 0.5
                else:
                    sp, df = "PEND", 0.0
                plan_items.append({"name": pn, "status": sp})
                w_done += (w_plan * pf) * df
            if hist_om > 0.0:
                eta_s = max(0.0, w_plan - w_done) + rem_h

        pct = round(min(100.0, max(0.0, 100.0 * (w_done / max(1.0, w_plan + w_heal_dyn)))), 1)
        pct = 99.0 if (cap_99 and pct > 99.0) else pct
        eta_lbl = EtaAndRendererMixin.format_duration_compact(eta_s) + (" [est. +heal]" if (h_act and eta_s is not None) else "")
        return {"pct": pct, "eta_s": round(eta_s, 1) if eta_s is not None else None, "eta_label": eta_lbl, "badge": badge, "cap_99": cap_99, "plan_items": plan_items, "sub_plan_items": sub_items, "w_plan": round(w_plan, 2), "w_done": round(w_done, 2), "w_heal_dyn": round(w_heal_dyn, 2), "infra_cache_mode": inf_mode}

    @staticmethod
    def render_compact_status(payload: Mapping[str, Any]) -> str:
        """Renders the 4 compact blocks (LOT/GLOBAL/PLAN/ACTIVE) in <=16 lines & <=2048 UTF-8 bytes, or IDLE."""
        batch, etl, prog = payload["batch"], payload["etl"], payload["progress"]
        if not batch.get("found") and etl is None:
            return "LOT    : IDLE (no active batch or ETL capsule detected)\nGLOBAL : 0.0% | ETA n/a\nPLAN   : -\nACTIVE : -\n"
        step = (batch.get("active_step") or {}) if batch.get("found") else {}
        st_lbl = prog["badge"] if prog["badge"] else str(step.get("status") or batch.get("queue_status") or "UNKNOWN")
        lot_ln = f"LOT    : {batch['build_id']} | {str(step.get('slug') or batch.get('batch_id') or '')} | {batch['mode']} | {st_lbl} | Q={batch['queued_count']}" if batch.get("found") else f"LOT    : STANDALONE ETL | dag={etl['dag_name']} | run={etl['run_id']}"
        el_s = float(etl["run_elapsed_s"]) if etl is not None else float(batch.get("duration_s") or 0.0)
        ex_b = f" | passes={batch['passes']} tok={batch['est_tok']}" if batch.get("found") else ""
        glob_ln = f"GLOBAL : {prog['pct']:.1f}% | elapsed={EtaAndRendererMixin.format_duration_compact(el_s)} | ETA {prog['eta_label']}{ex_b}"
        plan_str = " ".join(f"{it['name']}:{it['status']}" for it in prog["plan_items"][:8]) or "-"
        lines: List[str] = [lot_ln, glob_ln, f"PLAN   : {plan_str}"]
        if etl is not None and prog["sub_plan_items"] and prog["sub_plan_items"] != prog["plan_items"]:
            sub_str = " ".join(f"{it['name']}:{it['status']}" for it in prog["sub_plan_items"][:6])
            lines.append(f"         [{etl['dag_name']}] {sub_str}")
        if etl is not None:
            p_seg = f"{etl['progress_done']}/{etl['progress_total']} ({etl['rate_req_s']:.1f}/s)" if int(etl.get("progress_total") or 0) > 0 else (f"{etl.get('sub_step') or '-'} ({float(etl['stage_progress_frac']) * 100.0:.1f}%)" if etl.get("stage_progress_frac") is not None else (etl.get("sub_step") or "-"))
            m_tag = f" [{etl['infra_cache_mode']}]" if etl.get("infra_cache_mode") else ""
            hb_s = f"{etl['hb_age_s']:.0f}s" if etl.get("hb_age_s") is not None else "n/a"
            ddb_sp, app_chk = float(etl.get("duckdb_spill_mb") or 0.0), float(etl.get("app_chunks_mb") or 0.0)
            lines.append(f"ACTIVE : {etl['dag_name']}.{etl['active_stage']}{m_tag} | {p_seg} | RAM3C={etl['ram_3c_mb']:.0f}MB{' SHM' if etl.get('shm_fresh') else ''} spill={etl['spill_mb']:.0f}MB(ddb={ddb_sp:.0f}/chk={app_chk:.0f}) hb={hb_s}")
        else:
            hb_s = f"{batch['log_hb_age_s']:.0f}s" if batch.get("log_hb_age_s") is not None else "n/a"
            lines.append(f"ACTIVE : step={str(step.get('seq') or '01')} | log_hb={hb_s} | pid_alive={batch.get('batch_pid_alive')}")
        out = "\n".join(lines[:MAX_COMPACT_LINES]) + "\n"
        while len(out.encode("utf-8")) > MAX_COMPACT_BYTES and len(lines) > 4:
            lines.pop()
            out = "\n".join(lines) + "\n"
        return out

    @staticmethod
    def format_duration_compact(seconds: Optional[float]) -> str:
        """Formats duration in seconds as XhYYm / XmYYs / Xs / n/a."""
        if seconds is None or seconds < 0.0:
            return "n/a"
        tot = int(round(seconds))
        return f"{tot // 3600}h{(tot % 3600) // 60:02d}m" if tot >= 3600 else (f"{tot // 60}m{tot % 60:02d}s" if tot >= 60 else f"{tot}s")
