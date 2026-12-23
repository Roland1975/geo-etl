# tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py

import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.utils_config import resolve_toi_ring_spec
from core.utils.utils_execution import compute_toi_required_h3_res6, list_h3_res6_partitions, resolve_valhalla_cache_paths

logger = logging.getLogger(__name__)
_PILLAR_TABLES = frozenset({"edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"})


class InfraCacheAdminMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-52] H3 Res 6 Valhalla cache status, Stale_Hash observability, artifact verification & revisions."""

    @staticmethod
    def _resolve_active_v3_hashes(config: Dict[str, Any], eff_toi: str, cm_doc: Dict[str, Any], pm_doc: Dict[str, Any]) -> Dict[str, str]:
        rcfg_h = ""
        try: rcfg_h = compute_infra_routing_cfg_hash(config)
        except (FileNotFoundError, ValueError) as exc: logger.warning("[REG-VAL-11] Ignoring unavailable routing_cfg_hash: %s", exc)
        if not rcfg_h: rcfg_h = str(cm_doc.get("routing_cfg_hash") or pm_doc.get("routing_cfg_hash") or "")
        orig_h, tgt_h = "", ""
        ov_base = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        raw_rel, ov_ds = str(config["global.overture_release"]).strip().strip('"').strip("'"), str(config["global.overture_source_dataset"]).strip().strip('"').strip("'")
        ov_man_p = Path(str(config["global.overture_manifest_path"]).strip().strip('"').strip("'"))
        im_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        ov_rel = raw_rel if raw_rel.lower() != "active" else ""
        if not ov_rel and (ov_man_p.is_file() or (ov_base / "active").is_symlink()):
            try: ov_rel = resolve_active_overture_release(config)
            except (FileNotFoundError, ValueError) as exc: logger.warning("[REG-VAL-11] Ignoring unavailable active Overture release: %s", exc)
        if ov_rel:
            if not (ov_base / ov_rel / ov_ds).is_dir() and (ov_base / ov_rel / eff_toi).is_dir(): ov_ds = eff_toi
            if ov_man_p.is_file():
                try:
                    om_doc = json.loads(ov_man_p.read_text(encoding="utf-8"))
                    if isinstance(om_doc, dict) and str(om_doc.get("active_release") or "").strip() == ov_rel and isinstance(om_doc.get("datasets"), dict):
                        om_ent = om_doc["datasets"].get(ov_ds)
                        if isinstance(om_ent, dict):
                            orig_h = str(om_ent.get("overture_origins_hash") or "").strip().lower()
                            tgt_h = str(om_ent.get("overture_targets_hash") or "").strip().lower()
                except (OSError, ValueError) as exc: logger.warning("[REG-VAL-11] Ignoring unreadable overture_manifest.json %s: %s", ov_man_p.as_posix(), exc)
            ov_ds_man = ov_base / ov_rel / ov_ds / "dataset_manifest.json"
            if (not orig_h or not tgt_h) and ov_ds_man.is_file():
                try:
                    ov_doc = json.loads(ov_ds_man.read_text(encoding="utf-8"))
                    if isinstance(ov_doc, dict):
                        if not orig_h: orig_h = str(ov_doc.get("overture_origins_hash") or "").strip().lower()
                        if not tgt_h: tgt_h = str(ov_doc.get("overture_targets_hash") or "").strip().lower()
                except (OSError, ValueError) as exc: logger.warning("[REG-VAL-11] Ignoring unreadable dataset_manifest.json %s: %s", ov_ds_man.as_posix(), exc)
        if (not orig_h or not tgt_h) and im_p.is_file():
            try:
                im_doc = json.loads(im_p.read_text(encoding="utf-8"))
                if isinstance(im_doc, dict):
                    if not orig_h: orig_h = str(im_doc.get("overture_origins_hash") or "").strip().lower()
                    if not tgt_h: tgt_h = str(im_doc.get("overture_targets_hash") or "").strip().lower()
            except (OSError, ValueError) as exc: logger.warning("[REG-VAL-11] Ignoring unreadable infra_manifest.json %s: %s", im_p.as_posix(), exc)
        if not orig_h: orig_h = str(cm_doc.get("overture_origins_hash") or pm_doc.get("overture_origins_hash") or "")
        if not tgt_h: tgt_h = str(cm_doc.get("overture_targets_hash") or pm_doc.get("overture_targets_hash") or "")
        return {"overture_origins_hash": orig_h.strip().lower(), "overture_targets_hash": tgt_h.strip().lower(), "routing_cfg_hash": rcfg_h.strip().lower()}

    @classmethod
    def render_infra_cache_status(cls: Any, config: Dict[str, Any], profile_id: Optional[str] = None, toi_name: Optional[str] = None, show_hashes: bool = False) -> Dict[str, Any]:
        norm_prof = profile_id.strip().strip('"').strip("'") if profile_id and profile_id.strip() else None
        eff_cfg = dict(config, **{"global.active_gtfs_profile": norm_prof}) if norm_prof else config
        ci, v3 = resolve_valhalla_cache_paths(eff_cfg), resolve_valhalla_v3_cache_paths(eff_cfg)
        th, bh, pid = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"])
        eff_toi = (toi_name or str(eff_cfg["global.active_toi"])).strip().strip('"').strip("'")
        toi_key = f"global.toi_{eff_toi}"; ring_spec = None if toi_key in eff_cfg else resolve_toi_ring_spec(eff_cfg, eff_toi, require_enabled=False, profile_id_override=norm_prof)
        raw_bbox = eff_cfg[toi_key] if toi_key in eff_cfg else (ring_spec["bbox"] if ring_spec is not None else None)
        if raw_bbox is None: logger.error(f"[REG-VAL-11] [GLOBAL-CFG-2] Unknown TOI '{eff_toi}' (missing {toi_key})."); raise KeyError(f"[REG-VAL-11] [GLOBAL-CFG-2] Unknown TOI '{eff_toi}' (missing {toi_key}).")
        ab, req_tiles = [float(x) for x in raw_bbox], (list(ring_spec["h3_res6_tiles"]) if ring_spec is not None else compute_toi_required_h3_res6(eff_cfg, toi_slug=eff_toi))
        v3_cm_p, v3_pm_p = Path(v3["manifest_path"]), Path(v3["profile_manifest_path"]); has_v3 = v3_cm_p.is_file() or any(bool(list_h3_res6_partitions(Path(v3[k]))) for k in ("shared_isochrones_dir", "edges_res11_dir", "macro_edges_res9_dir", "transit_isochrones_dir", "transit_probes_res9_dir"))
        if has_v3:
            cm_doc, pm_doc = (json.loads(v3_cm_p.read_text(encoding="utf-8")) if v3_cm_p.is_file() else {}), (json.loads(v3_pm_p.read_text(encoding="utf-8")) if v3_pm_p.is_file() else {})
            cm_t: Dict[str, Any] = cm_doc["tables"] if isinstance(cm_doc, dict) and isinstance(cm_doc.get("tables"), dict) else {}; pm_t: Dict[str, Any] = pm_doc["tables"] if isinstance(pm_doc, dict) and isinstance(pm_doc.get("tables"), dict) else {}
            active_hashes = cls._resolve_active_v3_hashes(eff_cfg, eff_toi, cm_doc if isinstance(cm_doc, dict) else {}, pm_doc if isinstance(pm_doc, dict) else {})
            check_pairs = [(hk, hv) for hk, hv in active_hashes.items() if hv]
            v3_specs = (("shared_isochrones", "shared", Path(v3["shared_isochrones_dir"]), cm_t), ("transit_isochrones", "profile", Path(v3["transit_isochrones_dir"]), pm_t), ("edges_res11_cache", "shared", Path(v3["edges_res11_dir"]), cm_t), ("macro_edges_res9_cache", "shared", Path(v3["macro_edges_res9_dir"]), cm_t), ("transit_probes_res9_cache", "profile", Path(v3["transit_probes_res9_dir"]), pm_t))
            tables_info: Dict[str, Dict[str, Any]] = {}; parts_map: Dict[str, Dict[str, Path]] = {}; tm_map: Dict[str, Dict[str, Any]] = {}; req_base_ok: Dict[str, bool] = {}
            for tname, scope, tdir, src_m in v3_specs:
                parts = list_h3_res6_partitions(tdir); parts_map[tname] = parts; t_e = src_m.get(tname) if isinstance(src_m, dict) else None
                tm: Dict[str, Any] = t_e["tiles"] if isinstance(t_e, dict) and isinstance(t_e.get("tiles"), dict) else {}; tm_map[tname] = tm
                files = list(parts.values()); p_cnt = len(parts); r_cnt, sz_mb = sum(int(pq.read_metadata(p.as_posix()).num_rows) for p in files), round(sum(p.stat().st_size for p in files) / (1024.0 * 1024.0), 3)
                comp_c, part_c = sum(1 for t in parts if isinstance(tm.get(t), dict) and tm[t].get("status") == "complete"), sum(1 for t in parts if isinstance(tm.get(t), dict) and tm[t].get("status") == "partial")
                sent_c, req_ok = sum(1 for t in parts if isinstance(tm.get(t), dict) and (bool(tm[t].get("sentinel")) or int(tm[t].get("rows", 0)) == 0)), sum(1 for t in req_tiles if t in parts and isinstance(tm.get(t), dict) and tm[t].get("status") == "complete")
                if tname in _PILLAR_TABLES and check_pairs:
                    stale_c = sum(1 for t in parts if isinstance(tm.get(t), dict) and tm[t].get("status") == "complete" and any(str(tm[t].get(hk) or "").strip().lower() != exp_v for hk, exp_v in check_pairs))
                    req_stale_c = sum(1 for t in req_tiles if t in parts and isinstance(tm.get(t), dict) and tm[t].get("status") == "complete" and any(str(tm[t].get(hk) or "").strip().lower() != exp_v for hk, exp_v in check_pairs))
                else: stale_c, req_stale_c = 0, 0
                req_base_ok[tname] = bool(req_tiles) and req_ok == len(req_tiles)
                tables_info[tname] = {"scope": scope, "layout": "h3_res6_v3" if parts else "empty", "partitions": p_cnt, "complete": comp_c, "partial": part_c, "stale_hash": stale_c, "sentinels": sent_c, "rows": r_cnt, "size_mb": sz_mb, "complete_n_of_n": bool(req_tiles) and req_ok == len(req_tiles) and req_stale_c == 0}
            sh_p, tr_p, sh_tm, tr_tm = parts_map["shared_isochrones"], parts_map["transit_isochrones"], tm_map["shared_isochrones"], tm_map["transit_isochrones"]; u_pyr = sorted(set(sh_p) | set(tr_p))
            pyr_ok_set = {t for t in u_pyr if t in sh_p and t in tr_p and isinstance(sh_tm.get(t), dict) and sh_tm[t].get("status") == "complete" and isinstance(tr_tm.get(t), dict) and tr_tm[t].get("status") == "complete"}
            pyr_sent = sum(1 for t in u_pyr if (isinstance(sh_tm.get(t), dict) and (sh_tm[t].get("sentinel") or int(sh_tm[t].get("rows", 0)) == 0)) or (isinstance(tr_tm.get(t), dict) and (tr_tm[t].get("sentinel") or int(tr_tm[t].get("rows", 0)) == 0)))
            missing_tiles = [t for t in req_tiles if t not in pyr_ok_set]; covered_cnt = len(req_tiles) - len(missing_tiles)
            req_base_ok["valhalla_isochrones_pyramid"] = bool(req_tiles) and not missing_tiles
            tables_info["valhalla_isochrones_pyramid"] = {"scope": "shared+profile", "layout": "h3_res6_v3" if u_pyr else "empty", "partitions": len(u_pyr), "complete": len(pyr_ok_set), "partial": len(u_pyr) - len(pyr_ok_set), "stale_hash": 0, "sentinels": pyr_sent, "rows": tables_info["shared_isochrones"]["rows"] + tables_info["transit_isochrones"]["rows"], "size_mb": round(tables_info["shared_isochrones"]["size_mb"] + tables_info["transit_isochrones"]["size_mb"], 3), "complete_n_of_n": bool(req_tiles) and not missing_tiles}
            stale_hash_total = sum(int(tables_info[k]["stale_hash"]) for k in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"))
            base_n_of_n = all(req_base_ok[k] for k in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache", "valhalla_isochrones_pyramid"))
            complete_4 = bool(base_n_of_n and stale_hash_total == 0)
            complete_4_label = "OK" if complete_4 else ("STALE_HASH" if (base_n_of_n and stale_hash_total > 0) else "INCOMPLETE")
            ascii_rows: List[Tuple[str, ...]] = [(k, str(tables_info[k]["scope"]), str(tables_info[k]["layout"]), str(tables_info[k]["partitions"]), f"{tables_info[k]['complete']}/{tables_info[k]['partitions']}", str(tables_info[k]["partial"]), str(tables_info[k]["stale_hash"]), f"{tables_info[k]['rows']:,}", f"{tables_info[k]['size_mb']:.3f}") for k in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache", "valhalla_isochrones_pyramid", "shared_isochrones", "transit_isochrones")]
            v3_cdir = Path(v3["cache_dir"]); profiles = sorted({re.sub(r"__[0-9a-f]{8,}$", "", d.name) for d in (v3_cdir / "profiles").iterdir() if d.is_dir()}) if (v3_cdir / "profiles").is_dir() else []
            h_pfx = f"osm_graph_hash={v3['osm_graph_hash']} | tiles_hash={th} | gtfs_bundle_hash={bh} | " if show_hashes else ""
            print(f"=== 🗂️ VALHALLA CACHE STATUS (h3_res6_v3) ===\n{h_pfx}profile_id={pid} | TOI={eff_toi}: {covered_cnt}/{len(req_tiles)} covered | Complete_4_Tables={complete_4_label} | stale_hash_total={stale_hash_total} | profiles={profiles}\n" + format_ascii_table(("Table", "Scope", "Layout", "Partitions", "Complete", "Partial", "Stale_Hash", "Rows", "Size_MB"), ascii_rows))
            if missing_tiles: print(f"Missing H3 Res 6 tiles ({len(missing_tiles)}): {', '.join(missing_tiles)}" if show_hashes else f"Missing H3 Res 6 tiles: {len(missing_tiles)} (pass hashes=1 to list hashes)")
            return {"osm_graph_hash": str(v3["osm_graph_hash"]), "tiles_hash": th, "gtfs_bundle_hash": bh, "profile_id": pid, "cache_layout": "h3_res6_v3", "toi": eff_toi, "required_tiles_count": len(req_tiles), "covered_tiles_count": covered_cnt, "missing_tiles": missing_tiles, "complete_4_tables": complete_4, "complete_4_tables_status": complete_4_label, "stale_hash_total": stale_hash_total, "active_hashes": active_hashes, "tables": tables_info, "profiles": profiles}

        cache_dir, cm_p, pm_p = Path(ci["cache_dir"]), Path(ci["cache_dir"]) / "cache_manifest.json", Path(ci["profile_manifest_path"])
        cm_doc, pm_doc = (json.loads(cm_p.read_text(encoding="utf-8")) if cm_p.is_file() else {}), (json.loads(pm_p.read_text(encoding="utf-8")) if pm_p.is_file() else {})
        cm_tables: Dict[str, Any] = cm_doc["tables"] if isinstance(cm_doc, dict) and isinstance(cm_doc.get("tables"), dict) else {}; pm_tables: Dict[str, Any] = pm_doc["tables"] if isinstance(pm_doc, dict) and isinstance(pm_doc.get("tables"), dict) else {}
        raw_iso_e = pm_tables.get("valhalla_isochrones_res9"); tiles_meta: Dict[str, Any] = raw_iso_e["tiles"] if isinstance(raw_iso_e, dict) and isinstance(raw_iso_e.get("tiles"), dict) else {}
        table_specs = (("edges_res11_cache", "shared", Path(ci["edges_res11_dir"]), Path(ci["edges_res11_path"])), ("macro_edges_res9_cache", "shared", Path(ci["macro_edges_res9_dir"]), Path(ci["macro_edges_res9_path"])), ("transit_probes_res9_cache", "profile", Path(ci["transit_probes_res9_dir"]), Path(ci["transit_probes_res9_path"])), ("valhalla_isochrones_res9", "profile", Path(ci["isochrones_res9_dir"]), Path(ci["isochrones_res9_path"])))
        tables_info, ascii_rows = {}, []
        for tname, scope, tdir, legacy_p in table_specs:
            parts = list_h3_res6_partitions(tdir)
            layout, files, p_cnt = (("h3_res6_v2" if any(not p.name.startswith("h3_res6=") for p in parts.values()) else "h3_res6_v1"), list(parts.values()), len(parts)) if parts else (("monolithic", [legacy_p], 1) if legacy_p.is_file() else ("empty", [], 0))
            rows_cnt, size_mb = sum(int(pq.read_metadata(p.as_posix()).num_rows) for p in files), round(sum(p.stat().st_size for p in files) / (1024.0 * 1024.0), 3)
            src_e = (cm_tables if scope == "shared" else pm_tables).get(tname); t_tm: Dict[str, Any] = src_e["tiles"] if isinstance(src_e, dict) and isinstance(src_e.get("tiles"), dict) else {}
            comp_cnt = sum(1 for t in parts if isinstance(t_tm.get(t), dict) and t_tm[t].get("status") == "complete") if layout in ("h3_res6_v1", "h3_res6_v2") else 0; part_cnt = sum(1 for t in parts if isinstance(t_tm.get(t), dict) and t_tm[t].get("status") == "partial") if layout in ("h3_res6_v1", "h3_res6_v2") else 0
            tables_info[tname] = {"scope": scope, "layout": layout, "partitions": p_cnt, "complete": comp_cnt, "partial": part_cnt, "rows": rows_cnt, "size_mb": size_mb}
            ascii_rows.append((tname, scope, layout, str(p_cnt), str(comp_cnt), str(part_cnt), f"{rows_cnt:,}", f"{size_mb:.3f}"))
        iso_layout, iso_parts, missing_tiles = tables_info["valhalla_isochrones_res9"]["layout"], list_h3_res6_partitions(Path(ci["isochrones_res9_dir"])), []
        if iso_layout in ("h3_res6_v1", "h3_res6_v2"):
            for t_hex in req_tiles:
                tm_i: Any = tiles_meta.get(t_hex) if t_hex in iso_parts else None
                t_st, raw_ct = (str(tm_i.get("status", "")).strip(), tm_i.get("covered_tois")) if isinstance(tm_i, dict) else ("", None)
                t_cov = [str(x).strip() for x in (raw_ct if isinstance(raw_ct, list) else []) if isinstance(x, str) and x.strip()]
                if not (t_st == "complete" or (t_st == "partial" and (eff_toi in t_cov or any(f"global.toi_{ct}" in eff_cfg and len(eff_cfg[f"global.toi_{ct}"]) == 4 and float(eff_cfg[f"global.toi_{ct}"][0]) <= ab[0] and float(eff_cfg[f"global.toi_{ct}"][1]) <= ab[1] and float(eff_cfg[f"global.toi_{ct}"][2]) >= ab[2] and float(eff_cfg[f"global.toi_{ct}"][3]) >= ab[3] for ct in t_cov)))): missing_tiles.append(t_hex)
            covered_cnt = len(req_tiles) - len(missing_tiles)
        elif iso_layout == "monolithic":
            im_p = Path(str(eff_cfg["global.infra_manifest_path"]).strip().strip('"').strip("'")); im_doc: Dict[str, Any] = json.loads(im_p.read_text(encoding="utf-8")) if im_p.is_file() else {}
            raw_im_cov = im_doc.get("isochrones_coverage_tois"); cov_tois = [str(x).strip() for x in (raw_im_cov if isinstance(raw_im_cov, list) else []) if isinstance(x, str) and x.strip()]
            mono_ok = eff_toi in cov_tois or any(f"global.toi_{ct}" in eff_cfg and len(eff_cfg[f"global.toi_{ct}"]) == 4 and float(eff_cfg[f"global.toi_{ct}"][0]) <= ab[0] and float(eff_cfg[f"global.toi_{ct}"][1]) <= ab[1] and float(eff_cfg[f"global.toi_{ct}"][2]) >= ab[2] and float(eff_cfg[f"global.toi_{ct}"][3]) >= ab[3] for ct in cov_tois)
            covered_cnt, missing_tiles = (len(req_tiles), []) if mono_ok else (0, list(req_tiles))
        else: covered_cnt, missing_tiles = 0, list(req_tiles)
        cache_layout = "h3_res6_v2" if (any(v["layout"] == "h3_res6_v2" for v in tables_info.values()) or pm_doc.get("cache_layout") == "h3_res6_v2") else ("h3_res6_v1" if (any(v["layout"] == "h3_res6_v1" for v in tables_info.values()) or pm_doc.get("cache_layout") == "h3_res6_v1") else ("monolithic" if any(v["layout"] == "monolithic" for v in tables_info.values()) else "empty"))
        profiles = sorted({re.sub(r"__[0-9a-f]{8,}$", "", d.name) for d in (cache_dir / "profiles").iterdir() if d.is_dir()}) if (cache_dir / "profiles").is_dir() else []
        h_pfx = f"tiles_hash={th} | gtfs_bundle_hash={bh} | " if show_hashes else ""
        print(f"=== 🗂️ VALHALLA CACHE STATUS ({cache_layout}) ===\n{h_pfx}profile_id={pid} | TOI={eff_toi}: {covered_cnt}/{len(req_tiles)} covered | profiles={profiles}\n" + format_ascii_table(("Table", "Scope", "Layout", "Partitions", "Complete", "Partial", "Rows", "Size_MB"), ascii_rows))
        if missing_tiles: print(f"Missing H3 Res 6 tiles ({len(missing_tiles)}): {', '.join(missing_tiles)}" if show_hashes else f"Missing H3 Res 6 tiles: {len(missing_tiles)} (pass hashes=1 to list hashes)")
        return {"tiles_hash": th, "gtfs_bundle_hash": bh, "profile_id": pid, "cache_layout": cache_layout, "toi": eff_toi, "required_tiles_count": len(req_tiles), "covered_tiles_count": covered_cnt, "missing_tiles": missing_tiles, "tables": tables_info, "profiles": profiles}

    @staticmethod
    def verify_profile_cache_artifacts(cache_dir: Path, profile_id: str, expected_tiles_hash: Optional[str] = None, expected_bundle_hash: Optional[str] = None) -> Dict[str, Any]:
        profs_root = Path(cache_dir) / "profiles"
        v2_cand = profs_root / f"{profile_id}__{expected_bundle_hash}" if expected_bundle_hash else next((d for d in sorted(profs_root.glob(f"{profile_id}__*")) if d.is_dir() and re.search(r"__[0-9a-f]{8,}$", d.name)), None)
        prof_dir = v2_cand if (v2_cand is not None and v2_cand.is_dir()) else (profs_root / profile_id)
        pm_p = prof_dir / "profile_cache_manifest.json"
        if not pm_p.is_file(): logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: {pm_p}"); raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: {pm_p}")
        try: pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc: logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}: {exc}"); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}: {exc}") from exc
        if not isinstance(pm_doc, dict) or pm_doc.get("profile_id") != profile_id or (expected_tiles_hash is not None and pm_doc.get("tiles_hash") != expected_tiles_hash) or (expected_bundle_hash is not None and pm_doc.get("gtfs_bundle_hash") != expected_bundle_hash):
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}"); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}")
        iso_dir, iso_mono = prof_dir / "valhalla_isochrones_res9", prof_dir / "valhalla_isochrones_res9.parquet"
        tr_dir, v2_parts = prof_dir / "transit_isochrones", list_h3_res6_partitions(iso_dir)
        tr_parts = list_h3_res6_partitions(tr_dir)
        is_v3 = (pm_doc.get("cache_layout") == "h3_res6_v3") or (bool(tr_parts) and not v2_parts and not iso_mono.is_file())
        sh_parts: Dict[str, Path] = {}; check_items: List[Tuple[Optional[str], Path, Dict[str, Any]]] = []
        if is_v3:
            if not tr_parts: logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6_v3 partitions in {tr_dir}"); raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6_v3 partitions in {tr_dir}")
            layout = "h3_res6_v3"; sh_parts = list_h3_res6_partitions(Path(cache_dir) / "shared_isochrones")
            raw_tr = pm_doc["tables"].get("transit_isochrones") if isinstance(pm_doc.get("tables"), dict) else None
            tr_tm: Dict[str, Any] = raw_tr["tiles"] if isinstance(raw_tr, dict) and isinstance(raw_tr.get("tiles"), dict) else {}
            cm_p = Path(cache_dir) / "cache_manifest.json"
            cm_doc = json.loads(cm_p.read_text(encoding="utf-8")) if cm_p.is_file() else {}
            raw_sh = cm_doc["tables"].get("shared_isochrones") if isinstance(cm_doc, dict) and isinstance(cm_doc.get("tables"), dict) else None
            sh_tm: Dict[str, Any] = raw_sh["tiles"] if isinstance(raw_sh, dict) and isinstance(raw_sh.get("tiles"), dict) else {}
            check_items = [(t, p, tr_tm) for t, p in tr_parts.items()] + [(t, p, sh_tm) for t, p in sh_parts.items()]
        else:
            layout = ("h3_res6_v2" if any(not p.name.startswith("h3_res6=") for p in v2_parts.values()) else "h3_res6_v1") if v2_parts else ("monolithic" if iso_mono.is_file() else "")
            items: List[Tuple[Optional[str], Path]] = list(v2_parts.items()) if v2_parts else ([(None, iso_mono)] if iso_mono.is_file() else [])
            if not items: logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6 partitions in {iso_dir} and missing {iso_mono}"); raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6 partitions in {iso_dir} and missing {iso_mono}")
            raw_iso = pm_doc["tables"].get("valhalla_isochrones_res9") if isinstance(pm_doc.get("tables"), dict) else None
            tiles_meta: Dict[str, Any] = raw_iso["tiles"] if isinstance(raw_iso, dict) and isinstance(raw_iso.get("tiles"), dict) else {}
            check_items = [(t, p, tiles_meta) for t, p in items]
        total_rows = 0
        for tile_hex, p, t_meta_map in check_items:
            try: meta = pq.read_metadata(p.as_posix())
            except (OSError, pa.ArrowInvalid) as exc: logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Corrupted isochrones Parquet {p}: {exc}"); raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-52] Corrupted isochrones Parquet {p}: {exc}") from exc
            nrows, t_m = int(meta.num_rows), (t_meta_map.get(tile_hex) if tile_hex is not None else None)
            if tile_hex is not None and nrows == 0 and int(meta.num_row_groups) == 0 and int(meta.num_columns) > 0 and isinstance(t_m, dict) and t_m.get("status") == "complete" and (bool(t_m.get("sentinel")) or ("rows" in t_m and int(t_m["rows"]) == 0)): continue
            codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
            if nrows <= 0 or codec != "ZSTD": logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] {'Empty isochrones' if nrows <= 0 else 'Non-ZSTD isochrones'} Parquet {p} (rows={nrows}, compression={codec})."); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] {'Empty isochrones' if nrows <= 0 else 'Non-ZSTD isochrones'} Parquet {p} (rows={nrows}, compression={codec}).")
            total_rows += nrows
        if total_rows <= 0: logger.error("[REG-VAL-11] [GLOBAL-ARC-52] Empty isochrones profile cache (total_rows=0)."); raise ValueError("[REG-VAL-11] [GLOBAL-ARC-52] Empty isochrones profile cache (total_rows=0).")
        if is_v3: return {"layout": "h3_res6_v3", "profile_id": profile_id, "partitions_count": len(tr_parts), "shared_partitions_count": len(sh_parts), "total_rows": total_rows, "manifest": pm_doc}
        return {"layout": layout, "profile_id": profile_id, "partitions_count": len(check_items), "total_rows": total_rows, "manifest": pm_doc}

    @classmethod
    def inspect_cache_revisions(cls: Any, config: Dict[str, Any], limit: int = 10) -> List[Dict[str, Any]]:
        revs_dir = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'")).parent / "revisions"
        results: List[Dict[str, Any]] = []
        for rp in (sorted(revs_dir.glob("REV_*.json"), reverse=True)[:max(1, int(limit))] if revs_dir.is_dir() else []):
            try:
                doc = json.loads(rp.read_text(encoding="utf-8"))
                if not isinstance(doc, dict): raise ValueError("[REG-VAL-11] [GLOBAL-ARC-52] Revision manifest JSON root is not a dict")
                results.append({"revision_id": str(doc.get("revision_id") or rp.stem), "active_gtfs_profile": str(doc.get("active_gtfs_profile") or ""), "tiles_hash": str(doc.get("tiles_hash") or ""), "gtfs_bundle_hash": str(doc.get("gtfs_bundle_hash") or ""), "cache_layout": str(doc.get("cache_layout") or "monolithic"), "updated_at_utc": str(doc.get("updated_at_utc") or ""), "isochrones_covered_h3_res6_count": int(doc.get("isochrones_covered_h3_res6_count") or 0), "isochrones_complete_h3_res6_count": int(doc.get("isochrones_complete_h3_res6_count") or 0)})
            except (OSError, ValueError) as exc:
                logger.warning(f"[REG-VAL-11] [GLOBAL-ARC-52] Corrupted revision manifest {rp}: {exc}")
                results.append({"revision_id": rp.stem, "active_gtfs_profile": "", "tiles_hash": "", "gtfs_bundle_hash": "", "cache_layout": "CORRUPT", "updated_at_utc": "", "isochrones_covered_h3_res6_count": 0, "isochrones_complete_h3_res6_count": 0})
        return results
