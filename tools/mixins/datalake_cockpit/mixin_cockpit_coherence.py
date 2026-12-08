# tools/mixins/datalake_cockpit/mixin_cockpit_coherence.py

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.time_capsule.capsule_lineage import compute_cache_res6_hash
from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS

_V3_CACHE_TABLES: Tuple[str, ...] = ("edges_res11_cache", "macro_edges_res9_cache", "shared_isochrones", "transit_isochrones", "transit_probes_res9_cache")
_OVERTURE_ONLY_KEYS = frozenset({"overture_origins_hash", "overture_targets_hash"})


class CockpitCoherenceMixin:
    """[TOOL-DEVEX-12] Read-only 9-key triangle coherence evaluator, memoized TOI-scoped cache_res6_hash & 1-N graph."""

    @classmethod
    def compute_toi_scoped_cache_res6_hash(
        cls: Any, infra_store: Mapping[str, Any], res6_scope: Sequence[str], profile_id: str, memo: Dict[Tuple[str, str, str, Tuple[str, ...]], str],
    ) -> str:
        scope_sorted = tuple(sorted({str(t).strip().lower() for t in res6_scope if str(t).strip()}))
        if not scope_sorted: return str((infra_store.get("hashes") or {}).get("cache_res6_hash") or "").strip().lower()
        tmi: Mapping[str, Any] = infra_store["tile_meta_index"] if isinstance(infra_store.get("tile_meta_index"), Mapping) else {}
        act_prof = str(infra_store.get("active_gtfs_profile") or "").strip()
        eff_prof = str(profile_id or "").strip() or act_prof
        p_ent = tmi.get(eff_prof) or (tmi.get(act_prof) if act_prof else None)
        if not isinstance(p_ent, Mapping): return ""
        tiles_h = str(p_ent.get("tiles_hash") or (infra_store.get("hashes") or {}).get("tiles_hash") or "").strip()
        gtfs_h = str(p_ent.get("gtfs_bundle_hash") or (infra_store.get("hashes") or {}).get("gtfs_bundle_hash") or "").strip()
        if not tiles_h: return ""
        mkey = (tiles_h, gtfs_h, eff_prof, scope_sorted)
        if mkey in memo: return memo[mkey]

        p_tables: Mapping[str, Any] = p_ent["tables"] if isinstance(p_ent.get("tables"), Mapping) else {}
        p_dirs: Mapping[str, Any] = p_ent["table_dirs"] if isinstance(p_ent.get("table_dirs"), Mapping) else {}
        tables_fp: Dict[str, Dict[str, Dict[str, int]]] = {}
        needs_disk_fallback = False
        for tn in _V3_CACHE_TABLES:
            t_map: Mapping[str, Any] = p_tables[tn] if isinstance(p_tables.get(tn), Mapping) else {}
            entries: Dict[str, Dict[str, int]] = {}; missing_json: List[str] = []
            for tile_hex in scope_sorted:
                if tile_hex in t_map: entries[tile_hex] = {"rows": int(t_map[tile_hex]["rows"]), "size_bytes": int(t_map[tile_hex]["size_bytes"])}
                else: missing_json.append(tile_hex)
            if missing_json and tn in p_dirs and Path(str(p_dirs[tn])).is_dir() and any(t in list_h3_res6_partitions(Path(str(p_dirs[tn]))) for t in missing_json):
                needs_disk_fallback = True; break
            tables_fp[tn] = entries

        if needs_disk_fallback: digest = compute_cache_res6_hash(tiles_h, gtfs_h, eff_prof, scope_sorted, {tn: Path(str(p_dirs[tn])) for tn in _V3_CACHE_TABLES if tn in p_dirs})
        else:
            payload = json.dumps({"gtfs_bundle_hash": gtfs_h, "profile": eff_prof, "res6_scope": list(scope_sorted), "tables": tables_fp, "tiles_hash": tiles_h}, sort_keys=True, separators=(",", ":")).encode("utf-8")
            digest = hashlib.sha256(payload).hexdigest()[:16]
        memo[mkey] = digest
        return digest

    @classmethod
    def evaluate_triangle_coherence(cls: Any, overture_store: Mapping[str, Any], infra_store: Mapping[str, Any]) -> Dict[str, Any]:
        ov_rel = str(overture_store.get("active_release") or "").strip()
        im_rel, im_ds = str(infra_store.get("overture_release") or "").strip(), str(infra_store.get("overture_dataset") or "").strip()
        ds_key = f"{im_rel}/{im_ds}" if (im_rel and im_ds) else (f"{ov_rel}/{im_ds}" if (ov_rel and im_ds) else "")
        ov_datasets: Mapping[str, Any] = overture_store["datasets"] if isinstance(overture_store.get("datasets"), Mapping) else {}
        ov_act: Mapping[str, Any] = overture_store["active_datasets"] if isinstance(overture_store.get("active_datasets"), Mapping) else {}
        ov_rec = ov_datasets.get(ds_key) or (ov_act.get(im_ds) if im_ds else None)
        im_hashes: Mapping[str, Any] = infra_store["hashes"] if isinstance(infra_store.get("hashes"), Mapping) else {}

        drift_reasons: List[str] = []
        if ov_rel and im_rel and im_rel != ov_rel: drift_reasons.append(f"infra.overture_release({im_rel})!=overture.active_release({ov_rel})")
        if im_ds and not isinstance(ov_rec, Mapping): drift_reasons.append(f"missing_overture_dataset({ds_key})")
        elif isinstance(ov_rec, Mapping):
            for hk in ("overture_origins_hash", "overture_targets_hash"):
                ov_h, im_h = str(ov_rec.get(hk) or "").strip().lower(), str(im_hashes.get(hk) or "").strip().lower()
                if ov_h and im_h != ov_h: drift_reasons.append(f"infra.{hk}({im_h or 'MISSING'})!=overture({ov_h})")
        if (stale_tot := int(infra_store.get("stale_hash_total") or 0)) > 0: drift_reasons.append(f"infra_stale_hash_tiles({stale_tot})")

        ref_hashes: Dict[str, str] = {k: str(im_hashes.get(k) or "").strip().lower() for k in CANONICAL_9_HASH_KEYS}
        if isinstance(ov_rec, Mapping):
            for hk in ("overture_origins_hash", "overture_targets_hash"):
                if str(ov_rec.get(hk) or "").strip(): ref_hashes[hk] = str(ov_rec[hk]).strip().lower()
        return {"triangle_status": "TRIANGLE_DRIFT" if drift_reasons else "ALIGNED", "drift_reasons": drift_reasons, "active_reference_hashes": ref_hashes, "active_dataset_key": ds_key, "active_overture_release": ov_rel, "infra_overture_release": im_rel, "infra_overture_dataset": im_ds}

    @classmethod
    def evaluate_run_9key_matrix(
        cls: Any, run_rec: Mapping[str, Any], overture_store: Mapping[str, Any], infra_store: Mapping[str, Any], triangle: Mapping[str, Any], cache_memo: Dict[Tuple[str, str, str, Tuple[str, ...]], str],
    ) -> Dict[str, Any]:
        dag_n = str(run_rec.get("dag_name") or "").strip().lower()
        run_hashes: Mapping[str, Any] = run_rec["hashes"] if isinstance(run_rec.get("hashes"), Mapping) else {}
        run_rel, run_ds = str(run_rec.get("overture_release") or "").strip(), str(run_rec.get("overture_dataset") or "").strip()
        active_rel = str(overture_store.get("active_release") or "").strip()
        ref_hashes = dict(triangle.get("active_reference_hashes") or {})
        ov_act: Mapping[str, Any] = overture_store["active_datasets"] if isinstance(overture_store.get("active_datasets"), Mapping) else {}
        ov_ds_rec = ov_act.get(run_ds) if (run_ds and isinstance(ov_act.get(run_ds), Mapping)) else None
        if ov_ds_rec is not None:
            for hk in ("overture_origins_hash", "overture_targets_hash"):
                if str(ov_ds_rec.get(hk) or "").strip(): ref_hashes[hk] = str(ov_ds_rec[hk]).strip().lower()

        rel_ok = (not active_rel) or (not run_rel) or (run_rel == active_rel)
        eff_hashes: Dict[str, str] = {k: str(run_hashes.get(k) or "").strip().lower() for k in CANONICAL_9_HASH_KEYS}
        fb_src = ""; fb_keys: List[str] = []
        ov_fb_ok = (
            dag_n == "overture" and str(run_rec.get("status") or "").strip().upper() != "FAILED" and rel_ok and ov_ds_rec is not None
            and any(not eff_hashes[k] for k in _OVERTURE_ONLY_KEYS) and any(str(ov_ds_rec.get(k) or "").strip() for k in _OVERTURE_ONLY_KEYS)
            and all((not eff_hashes[k]) or (not str(ov_ds_rec.get(k) or "").strip()) or eff_hashes[k] == str(ov_ds_rec.get(k) or "").strip().lower() for k in _OVERTURE_ONLY_KEYS)
        )
        if ov_fb_ok and ov_ds_rec is not None:
            rid = str(run_rec.get("run_id") or "").strip()
            crit_a, crit_b = (bool(rid) and rid == str(ov_ds_rec.get("producer_run_id") or "").strip()), False
            if not crit_a and (ts_raw := str(run_rec.get("ts_utc") or "").strip()):
                try:
                    dt_s = datetime.fromisoformat(ts_raw[:-1] + "+00:00" if ts_raw.endswith("Z") else ts_raw)
                    s_ep = (dt_s if dt_s.tzinfo is not None else dt_s.replace(tzinfo=timezone.utc)).timestamp()
                    e_ep = s_ep + max(0.0, float(run_rec.get("wall_duration_s") or 0.0))
                    for dm in (ov_ds_rec.get("derived_manifests") or {}).values():
                        if not isinstance(dm, Mapping) or str(dm.get("status") or "").strip().upper() != "OK" or not (g_raw := str(dm.get("generated_at_utc") or "").strip()): continue
                        try:
                            dt_g = datetime.fromisoformat(g_raw[:-1] + "+00:00" if g_raw.endswith("Z") else g_raw)
                            g_ep = (dt_g if dt_g.tzinfo is not None else dt_g.replace(tzinfo=timezone.utc)).timestamp()
                            if s_ep - 60.0 <= g_ep <= e_ep + 120.0: crit_b = True; break
                        except ValueError: continue
                except (TypeError, ValueError): pass
            if crit_a or crit_b:
                for hk in CANONICAL_9_HASH_KEYS:
                    if hk in _OVERTURE_ONLY_KEYS and not eff_hashes[hk] and (av_h := str(ov_ds_rec.get(hk) or "").strip().lower()): eff_hashes[hk] = av_h; fb_keys.append(hk)
                if fb_keys: fb_src = "active_overture_manifest"

        exp_cache_h = cls.compute_toi_scoped_cache_res6_hash(infra_store, run_rec.get("res6_scope") or [], str(run_rec.get("profile") or ""), cache_memo) if dag_n in ("iso", "infra") else ""
        matrix: List[Dict[str, str]] = []; mismatched: List[str] = []; missing: List[str] = []
        matched_c, applicable_c = 0, 0
        for key in CANONICAL_9_HASH_KEYS:
            if dag_n == "overture" and key not in _OVERTURE_ONLY_KEYS:
                matrix.append({"key": key, "run_value": "", "active_value": "", "status": "N/A"}); continue
            applicable_c += 1
            rv = eff_hashes.get(key, "")
            av = exp_cache_h if key == "cache_res6_hash" else str(ref_hashes.get(key) or "").strip().lower()
            if not rv: st = "MISSING"; missing.append(key)
            elif not av or rv != av: st = "MISMATCH"; mismatched.append(key)
            else: st = "MATCH"; matched_c += 1
            matrix.append({"key": key, "run_value": rv, "active_value": av, "status": st})

        tri_drift = str(triangle.get("triangle_status") or "") == "TRIANGLE_DRIFT"
        run_ds_key = f"{run_rel}/{run_ds}" if (run_rel and run_ds) else ""
        ov_matches_drift_ds = (not run_ds_key) or run_ds_key == str(triangle.get("active_dataset_key") or "") or run_ds == str(triangle.get("infra_overture_dataset") or "")
        if tri_drift and (dag_n in ("iso", "infra") or (dag_n == "overture" and ov_matches_drift_ds)): c_status = "TRIANGLE_DRIFT"
        elif not mismatched and not missing and rel_ok and applicable_c > 0: c_status = "ALIGNED"
        else: c_status = "DRIFTED"
        return {"coherence_status": c_status, "matched_count": matched_c, "applicable_count": applicable_c, "mismatched_keys": mismatched, "missing_keys": missing, "expected_cache_res6_hash": exp_cache_h, "lineage_fallback_source": fb_src, "fallback_keys": fb_keys, "matrix": matrix}

    @classmethod
    def build_bidirectional_relation_graph(cls: Any, overture_store: Mapping[str, Any], infra_store: Mapping[str, Any], runs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        ov_to_ov: Dict[str, Set[str]] = {}; ov_to_irev: Dict[str, Set[str]] = {}; ov_to_irun: Dict[str, Set[str]] = {}; ov_to_iso: Dict[str, Set[str]] = {}
        irev_to_iso: Dict[str, Set[str]] = {}; irun_to_iso: Dict[str, Set[str]] = {}; batch_to_runs: Dict[str, Set[str]] = {}; lot_to_runs: Dict[str, Set[str]] = {}
        rev_by_vg: Dict[str, Set[str]] = {}; rev_by_tg: Dict[Tuple[str, str], Set[str]] = {}; rev_producer: Dict[str, str] = {}; irun_to_revs: Dict[str, Set[str]] = {}

        revs_all: List[Mapping[str, Any]] = list(infra_store.get("revisions") or [])
        if str(infra_store.get("revision_id") or "").strip() and all(str(r.get("revision_id") or "") != str(infra_store["revision_id"]) for r in revs_all):
            revs_all.append(infra_store)
        for rev in revs_all:
            rev_id = str(rev.get("revision_id") or "").strip()
            if not rev_id: continue
            r_rel, r_ds = str(rev.get("overture_release") or "").strip(), str(rev.get("overture_dataset") or "").strip()
            if r_rel and r_ds: ov_to_irev.setdefault(f"{r_rel}/{r_ds}", set()).add(rev_id)
            rh: Mapping[str, Any] = rev["hashes"] if isinstance(rev.get("hashes"), Mapping) else {}
            vg = str(rh.get("valhalla_graph_hash") or "").strip().lower()
            th, gh = str(rh.get("tiles_hash") or "").strip().lower(), str(rh.get("gtfs_bundle_hash") or "").strip().lower()
            if vg: rev_by_vg.setdefault(vg, set()).add(rev_id)
            if th and gh: rev_by_tg.setdefault((th, gh), set()).add(rev_id)
            if prod := str(rev.get("producer_run_id") or "").strip():
                rev_producer[rev_id] = prod
                irun_to_revs.setdefault(prod, set()).add(rev_id)

        irun_by_vg: Dict[str, Set[str]] = {}; irun_by_tg: Dict[Tuple[str, str], Set[str]] = {}
        for r in runs:
            rid, dag_n = str(r.get("run_id") or ""), str(r.get("dag_name") or "").lower()
            r_rel, r_ds = str(r.get("overture_release") or "").strip(), str(r.get("overture_dataset") or "").strip()
            dk = f"{r_rel}/{r_ds}" if (r_rel and r_ds) else ""
            if r.get("batch_id"): batch_to_runs.setdefault(str(r["batch_id"]), set()).add(rid)
            if r.get("lot_id"): lot_to_runs.setdefault(str(r["lot_id"]), set()).add(rid)
            if dag_n == "overture" and dk: ov_to_ov.setdefault(dk, set()).add(rid)
            elif dag_n == "infra":
                if dk: ov_to_irun.setdefault(dk, set()).add(rid)
                rh_i: Mapping[str, Any] = r["hashes"] if isinstance(r.get("hashes"), Mapping) else {}
                vg, th, gh = str(rh_i.get("valhalla_graph_hash") or "").strip().lower(), str(rh_i.get("tiles_hash") or "").strip().lower(), str(rh_i.get("gtfs_bundle_hash") or "").strip().lower()
                if vg: irun_by_vg.setdefault(vg, set()).add(rid)
                if th and gh: irun_by_tg.setdefault((th, gh), set()).add(rid)
            elif dag_n == "iso" and dk: ov_to_iso.setdefault(dk, set()).add(rid)

        infra_up: Dict[str, Dict[str, Any]] = {}; iso_up: Dict[str, Dict[str, Any]] = {}
        for r in runs:
            rid, dag_n = str(r.get("run_id") or ""), str(r.get("dag_name") or "").lower()
            r_rel, r_ds = str(r.get("overture_release") or "").strip(), str(r.get("overture_dataset") or "").strip()
            dk = f"{r_rel}/{r_ds}" if (r_rel and r_ds) else ""
            if dag_n == "infra":
                infra_up[rid] = {"overture_dataset_key": dk, "overture_run_ids": sorted(ov_to_ov.get(dk, set())), "produced_revision_ids": sorted(irun_to_revs.get(rid, set()))}
            elif dag_n == "iso":
                rh_s: Mapping[str, Any] = r["hashes"] if isinstance(r.get("hashes"), Mapping) else {}
                vg = str(rh_s.get("valhalla_graph_hash") or "").strip().lower()
                th, gh = str(rh_s.get("tiles_hash") or "").strip().lower(), str(rh_s.get("gtfs_bundle_hash") or "").strip().lower()
                m_revs = set(rev_by_vg.get(vg, set())) | set(rev_by_tg.get((th, gh), set()))
                m_iruns = set(irun_by_vg.get(vg, set())) | set(irun_by_tg.get((th, gh), set())) | {rev_producer[rv] for rv in m_revs if rv in rev_producer}
                for rv in m_revs: irev_to_iso.setdefault(rv, set()).add(rid)
                for ir in m_iruns: irun_to_iso.setdefault(ir, set()).add(rid)
                iso_up[rid] = {"overture_dataset_key": dk, "overture_run_ids": sorted(ov_to_ov.get(dk, set())), "infra_revision_ids": sorted(m_revs), "infra_run_ids": sorted(m_iruns)}

        return {
            "ov_to_overture_runs": {k: sorted(v) for k, v in sorted(ov_to_ov.items())}, "ov_to_infra_revisions": {k: sorted(v) for k, v in sorted(ov_to_irev.items())},
            "ov_to_infra_runs": {k: sorted(v) for k, v in sorted(ov_to_irun.items())}, "ov_to_iso_runs": {k: sorted(v) for k, v in sorted(ov_to_iso.items())},
            "infra_rev_to_iso_runs": {k: sorted(v) for k, v in sorted(irev_to_iso.items())}, "infra_run_to_iso_runs": {k: sorted(v) for k, v in sorted(irun_to_iso.items())},
            "infra_run_to_upstream": dict(sorted(infra_up.items())), "iso_run_to_upstream": dict(sorted(iso_up.items())),
            "batch_to_runs": {k: sorted(v) for k, v in sorted(batch_to_runs.items())}, "lot_to_runs": {k: sorted(v) for k, v in sorted(lot_to_runs.items())},
        }
