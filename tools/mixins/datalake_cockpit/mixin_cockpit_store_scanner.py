# tools/mixins/datalake_cockpit/mixin_cockpit_store_scanner.py

import json, logging, os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
from config.settings import CONFIG
from core.utils.utils_dag_routing import compute_infra_routing_cfg_hash, resolve_overture_derived_root
from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, OVERTURE_DERIVED_MANIFEST_SPECS

logger = logging.getLogger(__name__)
_PILLAR_TABLES = frozenset({"edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"})


class CockpitStoreScannerMixin:
    """[TOOL-DEVEX-12] Read-only O(1) JSON scanner for OVERTURE v3 and INFRA v3 stores (zero pq.read_metadata)."""

    @staticmethod
    def _read_json_safe(path: Path) -> Tuple[Optional[Dict[str, Any]], str]:
        if not path.is_file(): return None, "MISSING"
        try: loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("[TOOL-DEVEX-12] Unreadable JSON manifest %s: %s", path.as_posix(), exc)
            return None, "CORRUPT"
        return (loaded, "OK") if isinstance(loaded, dict) else (None, "CORRUPT")

    @classmethod
    def scan_overture_store(cls: Any, root_dir: Path, config: Mapping[str, Any]) -> Dict[str, Any]:
        raw_base = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        base_dir = raw_base if raw_base.is_absolute() else (root_dir / raw_base)
        raw_mp = Path(str(config["global.overture_manifest_path"]).strip().strip('"').strip("'"))
        manifest_path = raw_mp if raw_mp.is_absolute() else (root_dir / raw_mp)
        mdoc_opt, m_status = cls._read_json_safe(manifest_path)
        mdoc: Dict[str, Any] = mdoc_opt or {}
        active_release = str(mdoc.get("active_release") or "").strip()
        active_link = base_dir / "active"
        symlink_target = os.readlink(active_link) if active_link.is_symlink() else ""
        local_releases = sorted(d.name for d in base_dir.iterdir() if d.is_dir() and not d.name.startswith(".") and d.name not in ("manifests", "active")) if base_dir.is_dir() else []

        om_datasets: Dict[str, Any] = mdoc["datasets"] if isinstance(mdoc.get("datasets"), dict) else {}
        pairs_set = {(active_release, str(ds)) for ds in om_datasets.keys() if active_release}
        for rel in local_releases:
            for ds_dir in sorted(p for p in (base_dir / rel).iterdir() if p.is_dir() and not p.name.startswith(".")):
                pairs_set.add((rel, ds_dir.name))

        der_cfg: Mapping[str, Any] = config if "dags.registry" in config else {**{k: v for k, v in CONFIG.items() if k.startswith("dags.") or k.endswith(".execution_order")}, **config}
        datasets_by_key: Dict[str, Dict[str, Any]] = {}; active_datasets: Dict[str, Dict[str, Any]] = {}
        for rel, ds in sorted(pairs_set):
            ds_dir = base_dir / rel / ds
            ds_doc_opt, ds_status = cls._read_json_safe(ds_dir / "dataset_manifest.json")
            ds_doc: Dict[str, Any] = ds_doc_opt or {}
            om_ent: Dict[str, Any] = om_datasets[ds] if (rel == active_release and isinstance(om_datasets.get(ds), dict)) else {}
            try: der_root = resolve_overture_derived_root(der_cfg, release=rel, dataset=ds, ds_entry=om_ent, root_dir=root_dir, allow_legacy_fallback=True)
            except (FileNotFoundError, ValueError, KeyError) as exc: logger.debug("[TOOL-DEVEX-12] Falling back to legacy derived root for %s/%s: %s", rel, ds, exc); der_root = ds_dir / "derived"
            raw_der: Dict[str, Tuple[Optional[Dict[str, Any]], str, Path]] = {skey: (*cls._read_json_safe(der_root / ssub / sfname), der_root / ssub / sfname) for skey, ssub, sfname in OVERTURE_DERIVED_MANIFEST_SPECS}
            rt_doc, rt_st, _ = raw_der["routing"]
            rt_arts: Dict[str, Any] = rt_doc["artifacts"] if (rt_st == "OK" and isinstance(rt_doc, dict) and isinstance(rt_doc.get("artifacts"), dict)) else {}

            derived_info: Dict[str, Dict[str, Any]] = {}
            present_cnt, legacy_cnt = 0, 0
            for skey, _ssub, _sfname in OVERTURE_DERIVED_MANIFEST_SPECS:
                ddoc, dst, mp = raw_der[skey]
                if skey == "origins" and dst == "MISSING" and rt_st == "OK" and "ov_origins_res11" in rt_arts:
                    dst = "ABSENT/LEGACY"
                if dst == "OK": present_cnt += 1
                elif dst == "ABSENT/LEGACY": legacy_cnt += 1
                arts: Dict[str, Any] = ddoc["artifacts"] if (isinstance(ddoc, dict) and isinstance(ddoc.get("artifacts"), dict)) else {}
                dcsvs: Dict[str, Any] = ddoc["derived_csvs"] if (isinstance(ddoc, dict) and isinstance(ddoc.get("derived_csvs"), dict)) else {}
                t_rows = sum(int(a.get("row_count") or a.get("rows") or 0) for a in arts.values() if isinstance(a, dict))
                t_bytes = sum(int(a.get("size_bytes") or 0) for a in arts.values() if isinstance(a, dict))
                rel_p = mp.relative_to(root_dir).as_posix() if mp.is_relative_to(root_dir) else mp.as_posix()
                derived_info[skey] = {"status": dst, "path": rel_p, "artifacts_count": len(arts), "total_rows": t_rows, "total_size_mb": round(t_bytes / (1024.0 * 1024.0), 3), "derived_csvs_count": len(dcsvs), "generated_at_utc": str(ddoc.get("generated_at_utc") or "") if isinstance(ddoc, dict) else "", "manifest_schema": str(ddoc.get("manifest_schema") or "") if isinstance(ddoc, dict) else ""}
            files_map: Dict[str, Any] = ds_doc["files"] if isinstance(ds_doc.get("files"), dict) else {}
            tot_rows = int(om_ent.get("total_rows") or sum(int(f.get("rows") or 0) for f in files_map.values() if isinstance(f, dict)))
            ds_key = f"{rel}/{ds}"
            rec: Dict[str, Any] = {
                "key": ds_key, "release": rel, "dataset": ds, "is_active_release": (rel == active_release),
                "dataset_manifest_status": ds_status, "schema_version": str(ds_doc.get("schema_version") or om_ent.get("schema_version") or ""),
                "total_rows": tot_rows, "schemas_count": int(om_ent.get("schemas_count") or len(files_map)),
                "overture_origins_hash": str(ds_doc.get("overture_origins_hash") or om_ent.get("overture_origins_hash") or "").strip().lower(),
                "overture_targets_hash": str(ds_doc.get("overture_targets_hash") or om_ent.get("overture_targets_hash") or "").strip().lower(),
                "diff_severity": str(ds_doc.get("diff_severity") or om_ent.get("diff_severity") or ""),
                "producer_run_id": str(ds_doc.get("producer_run_id") or om_ent.get("producer_run_id") or "").strip(), "derived_run_id": str(om_ent.get("derived_run_id") or ds_doc.get("derived_run_id") or "").strip(), "updated_at_utc": str(ds_doc.get("updated_at_utc") or ""),
                "build_id": str(ds_doc.get("build_id") or mdoc.get("build_id") or ""), "lot_id": str(ds_doc.get("lot_id") or mdoc.get("lot_id") or ""),
                "batch_id": str(ds_doc.get("batch_id") or mdoc.get("batch_id") or ""), "git_commit": str(ds_doc.get("git_commit") or mdoc.get("git_commit") or ""),
                "derived_manifests": derived_info, "present_count": present_cnt, "legacy_absent_count": legacy_cnt, "expected_derived_count": len(OVERTURE_DERIVED_MANIFEST_SPECS),
            }
            datasets_by_key[ds_key] = rec
            if rel == active_release: active_datasets[ds] = rec

        revs_dir = manifest_path.parent / "revisions"
        revisions: List[Dict[str, Any]] = []
        for rp in (sorted(revs_dir.glob("OVERTURE_REV_*.json"), reverse=True) if revs_dir.is_dir() else []):
            rdoc_opt, rst = cls._read_json_safe(rp)
            rdoc: Dict[str, Any] = rdoc_opt or {}
            rds: Dict[str, Any] = rdoc["datasets"] if isinstance(rdoc.get("datasets"), dict) else {}
            revisions.append({"revision_id": str(rdoc.get("revision_id") or rp.stem), "status": rst, "active_release": str(rdoc.get("active_release") or ""), "schema_version": str(rdoc.get("schema_version") or ""), "updated_at_utc": str(rdoc.get("updated_at_utc") or ""), "previous_revision_id": str(rdoc.get("previous_revision_id") or ""), "build_id": str(rdoc.get("build_id") or ""), "lot_id": str(rdoc.get("lot_id") or ""), "batch_id": str(rdoc.get("batch_id") or ""), "git_commit": str(rdoc.get("git_commit") or ""), "datasets": {str(k): {"overture_origins_hash": str(v.get("overture_origins_hash") or "").strip().lower(), "overture_targets_hash": str(v.get("overture_targets_hash") or "").strip().lower(), "total_rows": int(v.get("total_rows") or 0)} for k, v in rds.items() if isinstance(v, dict)}})
        return {
            "manifest_status": m_status, "manifest_path": manifest_path.relative_to(root_dir).as_posix() if manifest_path.is_relative_to(root_dir) else manifest_path.as_posix(),
            "schema_version": str(mdoc.get("schema_version") or ""), "active_release": active_release, "symlink_target": symlink_target, "revision_id": str(mdoc.get("revision_id") or ""),
            "previous_revision_id": str(mdoc.get("previous_revision_id") or ""), "updated_at_utc": str(mdoc.get("updated_at_utc") or ""), "build_id": str(mdoc.get("build_id") or ""),
            "lot_id": str(mdoc.get("lot_id") or ""), "batch_id": str(mdoc.get("batch_id") or ""), "git_commit": str(mdoc.get("git_commit") or ""),
            "local_releases": local_releases, "datasets": datasets_by_key, "active_datasets": active_datasets, "revisions": revisions,
        }

    @classmethod
    def scan_infra_store(cls: Any, root_dir: Path, config: Mapping[str, Any], overture_store: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        raw_im, raw_vc = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'")), Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
        im_path, vcache_dir = (raw_im if raw_im.is_absolute() else (root_dir / raw_im)), (raw_vc if raw_vc.is_absolute() else (root_dir / raw_vc))
        im_doc_opt, im_status = cls._read_json_safe(im_path)
        im_doc: Dict[str, Any] = im_doc_opt or {}
        hashes: Dict[str, str] = {k: str(im_doc.get(k) or "").strip().lower() for k in CANONICAL_9_HASH_KEYS}
        if not hashes["tiles_hash"]: hashes["tiles_hash"] = str(im_doc.get("graph_hash") or "").strip().lower()
        compiled_tiles = sorted({str(t).strip().lower() for t in (im_doc.get("compiled_h3_res6_tiles") or []) if str(t).strip()})
        active_arts: Dict[str, Any] = im_doc["active_artifacts"] if isinstance(im_doc.get("active_artifacts"), dict) else {}
        osm_bundle_id, active_profile = str(im_doc.get("osm_bundle_id") or "").strip(), str(im_doc.get("active_gtfs_profile") or "").strip()

        raw_v3_c, raw_v3_p = str(active_arts.get("valhalla_v3_cache") or "").strip(), str(active_arts.get("valhalla_v3_profile_cache") or "").strip()
        v3_cdir = (Path(raw_v3_c) if Path(raw_v3_c).is_absolute() else (root_dir / raw_v3_c)) if raw_v3_c else (vcache_dir / f"{osm_bundle_id}__{hashes['osm_graph_hash']}" if (osm_bundle_id and hashes["osm_graph_hash"]) else vcache_dir)
        v3_pdir = (Path(raw_v3_p) if Path(raw_v3_p).is_absolute() else (root_dir / raw_v3_p)) if raw_v3_p else (v3_cdir / "profiles" / f"{active_profile}__{hashes['gtfs_bundle_hash']}" if (active_profile and hashes["gtfs_bundle_hash"]) else v3_cdir / "profiles")

        cm_doc_opt, cm_status = cls._read_json_safe(v3_cdir / "cache_manifest.json"); cm_doc: Dict[str, Any] = cm_doc_opt or {}
        cm_tables: Dict[str, Any] = cm_doc["tables"] if isinstance(cm_doc.get("tables"), dict) else {}
        prof_cands: List[Path] = sorted((v3_cdir / "profiles").glob("*/profile_cache_manifest.json")) if (v3_cdir / "profiles").is_dir() else []
        active_pm_p = v3_pdir / "profile_cache_manifest.json"
        active_pm_exists = active_pm_p.is_file()
        active_pm_resolved: Optional[Path] = active_pm_p.resolve() if active_pm_exists else None
        if active_pm_resolved is not None and all(c.resolve() != active_pm_resolved for c in prof_cands): prof_cands.append(active_pm_p)
        tile_meta_index: Dict[str, Dict[str, Any]] = {}
        act_doc_opt, act_st = cls._read_json_safe(active_pm_p) if active_pm_exists else (None, "MISSING")
        active_pm_locked = active_pm_exists and act_st == "OK" and isinstance(act_doc_opt, dict)
        active_pm_doc: Dict[str, Any] = act_doc_opt if (active_pm_locked and isinstance(act_doc_opt, dict)) else {}
        for pm_p in prof_cands:
            pdoc, pst = cls._read_json_safe(pm_p)
            if pst != "OK" or not isinstance(pdoc, dict): continue
            pid = str(pdoc.get("profile_id") or "").strip() or pm_p.parent.name.split("__")[0]
            p_gtfs = str(pdoc.get("gtfs_bundle_hash") or "").strip().lower()
            is_active_pm = active_pm_resolved is not None and pm_p.resolve() == active_pm_resolved
            gtfs_match = bool(hashes["gtfs_bundle_hash"]) and p_gtfs == hashes["gtfs_bundle_hash"]
            if not active_pm_exists and not active_pm_locked:
                if pid == active_profile and gtfs_match: active_pm_doc, active_pm_locked = pdoc, True
                elif not active_pm_doc: active_pm_doc = pdoc
            if (pid == active_profile and active_pm_exists and not is_active_pm) or (pid in tile_meta_index and not gtfs_match and (pid != active_profile or not active_pm_exists)): continue
            ptables: Dict[str, Any] = pdoc["tables"] if isinstance(pdoc.get("tables"), dict) else {}
            t_idx: Dict[str, Dict[str, Dict[str, int]]] = {}
            for tn, src_m in (("edges_res11_cache", cm_tables), ("macro_edges_res9_cache", cm_tables), ("shared_isochrones", cm_tables), ("transit_isochrones", ptables), ("transit_probes_res9_cache", ptables)):
                te = src_m.get(tn)
                tm: Dict[str, Any] = te["tiles"] if (isinstance(te, dict) and isinstance(te.get("tiles"), dict)) else {}
                t_idx[tn] = {str(tk).strip().lower(): {"rows": int(tv["rows"]), "size_bytes": int(tv["size_bytes"])} for tk, tv in tm.items() if isinstance(tv, dict) and "rows" in tv and "size_bytes" in tv}
            tile_meta_index[pid] = {
                "profile_id": pid, "tiles_hash": str(pdoc.get("tiles_hash") or pdoc.get("graph_hash") or hashes["tiles_hash"]).strip().lower(),
                "gtfs_bundle_hash": str(pdoc.get("gtfs_bundle_hash") or hashes["gtfs_bundle_hash"]).strip().lower(), "tables": t_idx,
                "table_dirs": {"edges_res11_cache": (v3_cdir / "shared_routing" / "edges_res11_cache").as_posix(), "macro_edges_res9_cache": (v3_cdir / "shared_routing" / "macro_edges_res9_cache").as_posix(), "shared_isochrones": (v3_cdir / "shared_isochrones").as_posix(), "transit_isochrones": (pm_p.parent / "transit_isochrones").as_posix(), "transit_probes_res9_cache": (pm_p.parent / "transit_probes_res9_cache").as_posix()},
            }

        ov_rel, ov_ds = str(im_doc.get("overture_release") or "").strip(), str(im_doc.get("overture_dataset") or "").strip()
        ov_ds_rec = ((overture_store.get("datasets") or {}).get(f"{ov_rel}/{ov_ds}") or (overture_store.get("active_datasets") or {}).get(ov_ds)) if isinstance(overture_store, Mapping) else None
        exp_orig = str(ov_ds_rec.get("overture_origins_hash") or "").strip().lower() if isinstance(ov_ds_rec, Mapping) else hashes["overture_origins_hash"]
        exp_tgt = str(ov_ds_rec.get("overture_targets_hash") or "").strip().lower() if isinstance(ov_ds_rec, Mapping) else hashes["overture_targets_hash"]
        exp_rcfg = ""
        if (root_dir / "config/csv").is_dir():
            try: exp_rcfg = str(compute_infra_routing_cfg_hash(config) or "").strip().lower()
            except (FileNotFoundError, ValueError) as exc: logger.warning("[TOOL-DEVEX-12] Ignoring unavailable routing_cfg_hash: %s", exc)
        exp_rcfg = exp_rcfg or hashes["routing_cfg_hash"] or str(cm_doc.get("routing_cfg_hash") or active_pm_doc.get("routing_cfg_hash") or "").strip().lower()
        check_pairs = [(hk, hv) for hk, hv in (("overture_origins_hash", exp_orig), ("overture_targets_hash", exp_tgt), ("routing_cfg_hash", exp_rcfg)) if hv]

        pm_tables: Dict[str, Any] = active_pm_doc["tables"] if isinstance(active_pm_doc.get("tables"), dict) else {}
        tables_stats: Dict[str, Dict[str, Any]] = {}; tm_by_tbl: Dict[str, Dict[str, Any]] = {}
        for tname, scope, src_m in (("shared_isochrones", "shared", cm_tables), ("edges_res11_cache", "shared", cm_tables), ("macro_edges_res9_cache", "shared", cm_tables), ("transit_isochrones", "profile", pm_tables), ("transit_probes_res9_cache", "profile", pm_tables)):
            te = src_m.get(tname)
            tm_d: Dict[str, Any] = te["tiles"] if (isinstance(te, dict) and isinstance(te.get("tiles"), dict)) else {}
            tm_by_tbl[tname] = tm_d
            exp_n = len(compiled_tiles) if compiled_tiles else len(tm_d)
            comp_c = sum(1 for m in tm_d.values() if isinstance(m, dict) and m.get("status") == "complete")
            part_c = sum(1 for m in tm_d.values() if isinstance(m, dict) and m.get("status") == "partial")
            sent_c = sum(1 for m in tm_d.values() if isinstance(m, dict) and (bool(m.get("sentinel")) or int(m.get("rows") or 0) == 0))
            rows_c = sum(int(m.get("rows") or 0) for m in tm_d.values() if isinstance(m, dict))
            sz_mb = round(sum(int(m.get("size_bytes") or 0) for m in tm_d.values() if isinstance(m, dict)) / (1024.0 * 1024.0), 3)
            stale_c = sum(1 for m in tm_d.values() if isinstance(m, dict) and m.get("status") == "complete" and any(str(m.get(hk) or "").strip().lower() != hv for hk, hv in check_pairs)) if (tname in _PILLAR_TABLES and check_pairs) else 0
            tables_stats[tname] = {"scope": scope, "expected": exp_n, "covered": comp_c + part_c, "complete": comp_c, "partial": part_c, "sentinels": sent_c, "rows": rows_c, "size_mb": sz_mb, "stale_hash": stale_c}

        sh_tm, tr_tm = tm_by_tbl["shared_isochrones"], tm_by_tbl["transit_isochrones"]
        u_pyr = set(sh_tm) | set(tr_tm)
        pyr_comp = sum(1 for t in u_pyr if isinstance(sh_tm.get(t), dict) and sh_tm[t].get("status") == "complete" and isinstance(tr_tm.get(t), dict) and tr_tm[t].get("status") == "complete")
        pyr_cov = sum(1 for t in u_pyr if (isinstance(sh_tm.get(t), dict) and sh_tm[t].get("status") in ("complete", "partial")) or (isinstance(tr_tm.get(t), dict) and tr_tm[t].get("status") in ("complete", "partial")))
        pyr_sent = sum(1 for t in u_pyr if (isinstance(sh_tm.get(t), dict) and (bool(sh_tm[t].get("sentinel")) or int(sh_tm[t].get("rows") or 0) == 0)) or (isinstance(tr_tm.get(t), dict) and (bool(tr_tm[t].get("sentinel")) or int(tr_tm[t].get("rows") or 0) == 0)))
        tables_stats["valhalla_isochrones_pyramid"] = {"scope": "shared+profile", "expected": len(compiled_tiles) if compiled_tiles else len(u_pyr), "covered": pyr_cov, "complete": pyr_comp, "partial": max(0, pyr_cov - pyr_comp), "sentinels": pyr_sent, "rows": tables_stats["shared_isochrones"]["rows"] + tables_stats["transit_isochrones"]["rows"], "size_mb": round(tables_stats["shared_isochrones"]["size_mb"] + tables_stats["transit_isochrones"]["size_mb"], 3), "stale_hash": 0}

        stale_total = sum(int(tables_stats[k]["stale_hash"]) for k in _PILLAR_TABLES)
        base_ok = all(tables_stats[k]["expected"] > 0 and tables_stats[k]["complete"] >= tables_stats[k]["expected"] for k in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache", "valhalla_isochrones_pyramid"))
        c4_status = "OK" if (base_ok and stale_total == 0) else ("STALE_HASH" if (base_ok and stale_total > 0) else "INCOMPLETE")

        revs_dir = im_path.parent / "revisions"
        revisions_inf: List[Dict[str, Any]] = []
        for rp in (sorted(revs_dir.glob("REV_*.json"), reverse=True) if revs_dir.is_dir() else []):
            rdoc_opt, rst = cls._read_json_safe(rp)
            rdoc = rdoc_opt or {}
            r_hashes = {k: str(rdoc.get(k) or "").strip().lower() for k in CANONICAL_9_HASH_KEYS}
            if not r_hashes["tiles_hash"]: r_hashes["tiles_hash"] = str(rdoc.get("graph_hash") or "").strip().lower()
            revisions_inf.append({"revision_id": str(rdoc.get("revision_id") or rp.stem), "status": rst, "previous_revision_id": str(rdoc.get("previous_revision_id") or ""), "producer_run_id": str(rdoc.get("producer_run_id") or ""), "active_gtfs_profile": str(rdoc.get("active_gtfs_profile") or ""), "cache_layout": str(rdoc.get("cache_layout") or ""), "updated_at_utc": str(rdoc.get("updated_at_utc") or ""), "overture_release": str(rdoc.get("overture_release") or ""), "overture_dataset": str(rdoc.get("overture_dataset") or ""), "build_id": str(rdoc.get("build_id") or ""), "lot_id": str(rdoc.get("lot_id") or ""), "batch_id": str(rdoc.get("batch_id") or ""), "git_commit": str(rdoc.get("git_commit") or ""), "hashes": r_hashes, "compiled_tiles_count": len(rdoc.get("compiled_h3_res6_tiles") or [])})
        return {
            "manifest_status": im_status, "cache_manifest_status": cm_status, "manifest_path": im_path.relative_to(root_dir).as_posix() if im_path.is_relative_to(root_dir) else im_path.as_posix(),
            "schema_version": str(im_doc.get("schema_version") or ""), "revision_id": str(im_doc.get("revision_id") or ""), "previous_revision_id": str(im_doc.get("previous_revision_id") or ""),
            "producer_run_id": str(im_doc.get("producer_run_id") or ""), "active_gtfs_profile": active_profile, "cache_layout": str(im_doc.get("cache_layout") or im_doc.get("v3_cache_layout") or ""),
            "drop_date": str(im_doc.get("drop_date") or ""), "osm_release": str(im_doc.get("osm_release") or ""), "gtfs_release": str(im_doc.get("gtfs_release") or ""), "osm_bundle_id": osm_bundle_id,
            "transit_reference_date": str(im_doc.get("transit_reference_date") or ""), "transit_reference_time": str(im_doc.get("transit_reference_time") or ""), "updated_at_utc": str(im_doc.get("updated_at_utc") or ""),
            "overture_release": ov_rel, "overture_dataset": ov_ds, "build_id": str(im_doc.get("build_id") or ""), "lot_id": str(im_doc.get("lot_id") or ""), "batch_id": str(im_doc.get("batch_id") or ""),
            "git_commit": str(im_doc.get("git_commit") or ""), "compiled_h3_res6_tiles": compiled_tiles, "compiled_tiles_count": len(compiled_tiles), "isochrones_coverage_tois": list(im_doc.get("isochrones_coverage_tois") or []),
            "hashes": hashes, "expected_pillar_hashes": {"overture_origins_hash": exp_orig, "overture_targets_hash": exp_tgt, "routing_cfg_hash": exp_rcfg}, "tables": tables_stats, "stale_hash_total": stale_total,
            "complete_4_tables_status": c4_status, "profiles": sorted(tile_meta_index.keys()), "tile_meta_index": tile_meta_index, "revisions": revisions_inf,
        }
