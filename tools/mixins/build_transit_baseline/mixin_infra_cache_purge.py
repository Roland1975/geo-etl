# tools/mixins/build_transit_baseline/mixin_infra_cache_purge.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Sequence, Tuple
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq

from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path, valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.utils_execution import compute_toi_required_h3_res6, list_h3_res6_partitions, resolve_valhalla_cache_paths

logger = logging.getLogger(__name__)
_V3_SHARED_TABLES = ("shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache")
_V3_PROFILE_TABLES = ("transit_isochrones", "transit_probes_res9_cache")
_V2_SHARED_TABLES = ("edges_res11_cache", "macro_edges_res9_cache")
_V2_PROFILE_TABLES = ("transit_probes_res9_cache", "valhalla_isochrones_res9")
_ALL_CACHE_TABLES = frozenset(_V3_SHARED_TABLES + _V3_PROFILE_TABLES + ("valhalla_isochrones_res9",))


class InfraCachePurgeMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-52] Selective H3 Res 6 Valhalla cache purge supporting h3_res6_v3 and h3_res6_v2."""

    @staticmethod
    def _atomic_write_json(target_p: Path, doc: Dict[str, Any]) -> None:
        tmp_p = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}"
        try:
            tmp_p.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_p, target_p)
        except Exception as exc:
            tmp_p.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] Failed atomic manifest write {target_p}: {exc}")
            raise RuntimeError(f"[REG-VAL-11] Failed atomic manifest write {target_p}: {exc}") from exc

    @staticmethod
    def _refresh_v3_table_entry(tdir: Path, prev_raw: Any) -> Dict[str, Any]:
        disk_p = list_h3_res6_partitions(tdir)
        rem = list(disk_p.values())
        r_cnt = sum(int(pq.read_metadata(f.as_posix()).num_rows) for f in rem)
        sz_mb = round(sum(f.stat().st_size for f in rem) / (1024.0 * 1024.0), 4)
        entry: Dict[str, Any] = dict(prev_raw) if isinstance(prev_raw, dict) else {}
        prev_tiles: Dict[str, Any] = dict(entry["tiles"]) if isinstance(entry.get("tiles"), dict) else {}
        new_tiles = {k: v for k, v in prev_tiles.items() if k in disk_p}
        comp_c = sum(1 for v in new_tiles.values() if isinstance(v, dict) and v.get("status") == "complete")
        prev_ok = bool(entry.get("is_complete_n_of_n", True))
        is_comp = bool(prev_ok and len(new_tiles) > 0 and comp_c == len(new_tiles) and len(new_tiles) == len(prev_tiles))
        entry.update({
            "tiles": new_tiles, "complete_tiles_count": comp_c, "total_tiles_count": len(new_tiles),
            "partitions_count": len(disk_p), "rows": r_cnt, "total_rows": r_cnt, "size_mb": sz_mb,
            "is_complete_n_of_n": is_comp,
        })
        return entry

    @classmethod
    def purge_infra_cache_selective(
        cls: Any, config: Dict[str, Any], h3_res6_list: Optional[Sequence[str]] = None,
        profile_id: Optional[str] = None, table_name: Optional[str] = None,
        all_cache: bool = False, dry_run: bool = False,
    ) -> Dict[str, Any]:
        raw_items = [h3_res6_list] if isinstance(h3_res6_list, str) else list(h3_res6_list or [])
        norm_tiles: List[str] = []
        for tok in (s.strip().lower() for item in raw_items for s in str(item).split(",") if s.strip()):
            try: c_int = h3_int.str_to_int(tok)
            except ValueError as exc: logger.error(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}': {exc}"); raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}': {exc}") from exc
            if not h3_int.is_valid_cell(c_int) or h3_int.get_resolution(c_int) != 6: logger.error(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}' (expected resolution 6)."); raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}' (expected resolution 6).")
            if tok not in norm_tiles: norm_tiles.append(tok)
        norm_profile = profile_id.strip().strip('"').strip("'") if profile_id and profile_id.strip() else None
        norm_table = table_name.strip().strip('"').strip("'") if table_name and table_name.strip() else None
        if norm_table is not None and norm_table not in _ALL_CACHE_TABLES: logger.error(f"[REG-VAL-11] Unknown cache table '{norm_table}'."); raise ValueError(f"[REG-VAL-11] Unknown cache table '{norm_table}'.")
        if not all_cache and not norm_tiles and not norm_profile and not norm_table: logger.error("[REG-VAL-11] Selective cache purge requires at least one filter (h3_res6, profile, table) or explicit --all."); raise ValueError("[REG-VAL-11] Selective cache purge requires at least one filter (h3_res6, profile, table) or explicit --all.")

        ci, v3 = resolve_valhalla_cache_paths(config), resolve_valhalla_v3_cache_paths(config)
        has_v3 = Path(v3["manifest_path"]).is_file() or any(bool(list_h3_res6_partitions(Path(v3[k]))) for k in ("shared_isochrones_dir", "edges_res11_dir", "macro_edges_res9_dir", "transit_isochrones_dir", "transit_probes_res9_dir"))
        use_v3 = bool(has_v3 and norm_table != "valhalla_isochrones_res9")
        cache_layout = "h3_res6_v3" if use_v3 else "h3_res6_v2"
        cache_dir = Path(v3["cache_dir"]) if use_v3 else Path(ci["cache_dir"])
        tiles_hash = str(v3["tiles_hash"]) if use_v3 else str(ci["tiles_hash"])
        osm_graph_hash = str(v3["osm_graph_hash"]) if use_v3 else None
        filters = {"h3_res6": norm_tiles, "profile": norm_profile, "table": norm_table, "all": bool(all_cache)}
        v3_sh_dirs: Dict[str, Path] = {"shared_isochrones": cache_dir / "shared_isochrones", "edges_res11_cache": cache_dir / "shared_routing" / "edges_res11_cache", "macro_edges_res9_cache": cache_dir / "shared_routing" / "macro_edges_res9_cache"}

        with infra_swap_lock(resolve_infra_swap_lock_path(config), exclusive=True), valhalla_cache_write_lock(cache_dir):
            profs_root = cache_dir / "profiles"
            target_prof_entries: List[Tuple[str, Path]] = [(re.sub(r"__[0-9a-f]{8,}$", "", d.name), d) for d in sorted(profs_root.iterdir()) if d.is_dir() and (norm_profile is None or d.name == norm_profile or re.sub(r"__[0-9a-f]{8,}$", "", d.name) == norm_profile)] if profs_root.is_dir() else []
            to_remove_map: Dict[str, Path] = {}; purge_prof_entries: List[Tuple[str, Path]] = []
            sh_tbls, pf_tbls = (_V3_SHARED_TABLES, _V3_PROFILE_TABLES) if use_v3 else (_V2_SHARED_TABLES, _V2_PROFILE_TABLES)
            scope_dirs: List[Tuple[Path, str]] = [((v3_sh_dirs[t] if use_v3 else cache_dir / t), t) for t in sh_tbls if norm_profile is None and (norm_table is None or norm_table == t)]
            if norm_profile is not None and not norm_tiles and norm_table is None:
                for pid, pdir in target_prof_entries: purge_prof_entries.append((pid, pdir)); to_remove_map.update({p.as_posix(): p for p in sorted(f for f in pdir.rglob("*") if f.is_file())})
            else:
                scope_dirs.extend((pdir / t, t) for _, pdir in target_prof_entries for t in pf_tbls if norm_table is None or norm_table == t)
            for tdir, t in scope_dirs:
                disk_t = list_h3_res6_partitions(tdir)
                cands = [disk_t[h] for h in norm_tiles if h in disk_t] if norm_tiles else (list(disk_t.values()) + ([] if use_v3 else [tdir.parent / f"{t}.parquet"]))
                to_remove_map.update({p.as_posix(): p for p in cands if p.is_file()})
            to_remove = [to_remove_map[k] for k in sorted(to_remove_map)]
            freed_mb, removed_files = round(sum(p.stat().st_size for p in to_remove) / (1024.0 * 1024.0), 3), [p.relative_to(cache_dir).as_posix() for p in to_remove]
            if dry_run:
                res_dry: Dict[str, Any] = {"dry_run": True, "cache_layout": cache_layout, "tiles_hash": tiles_hash, "filters": filters, "removed_files": removed_files, "removed_count": len(removed_files), "freed_mb": freed_mb, "manifests_updated": []}
                if osm_graph_hash is not None: res_dry["osm_graph_hash"] = osm_graph_hash
                return res_dry
            for p in to_remove: p.unlink(missing_ok=True)
            for _, pdir in purge_prof_entries: shutil.rmtree(pdir, ignore_errors=True)
            now_iso, manifests_updated, cm_p = datetime.now(timezone.utc).isoformat(), [], cache_dir / "cache_manifest.json"
            im_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))

            if use_v3:
                sh_comp: Dict[str, Dict[str, Any]] = {}; sh_tiles_after: Dict[str, Any] = {}
                if cm_p.is_file():
                    cm_doc = json.loads(cm_p.read_text(encoding="utf-8"))
                    cm_tables: Dict[str, Any] = cm_doc["tables"] if isinstance(cm_doc.get("tables"), dict) else {}
                    for t in _V3_SHARED_TABLES:
                        if t in cm_tables or norm_table == t or all_cache:
                            cm_tables[t] = cls._refresh_v3_table_entry(v3_sh_dirs[t], cm_tables.get(t))
                            sh_comp[t] = {"complete": int(cm_tables[t]["complete_tiles_count"]), "total": int(cm_tables[t]["total_tiles_count"]), "is_complete_n_of_n": bool(cm_tables[t]["is_complete_n_of_n"])}
                    if isinstance(cm_tables.get("shared_isochrones"), dict) and isinstance(cm_tables["shared_isochrones"].get("tiles"), dict):
                        sh_tiles_after = cm_tables["shared_isochrones"]["tiles"]
                    cm_doc["tables"], cm_doc["updated_at_utc"] = cm_tables, now_iso
                    if isinstance(cm_doc.get("profiles"), dict):
                        for pid, _ in purge_prof_entries: cm_doc["profiles"].pop(pid, None)
                    cls._atomic_write_json(cm_p, cm_doc); manifests_updated.append(cm_p.as_posix())
                purged_pids = {pid for pid, _ in purge_prof_entries}
                prof_comp_map: Dict[str, Dict[str, Dict[str, Any]]] = {pid: {t: {"complete": 0, "total": 0, "is_complete_n_of_n": False} for t in _V3_PROFILE_TABLES} for pid in purged_pids}
                v3_iso_counts: Dict[str, Tuple[int, int]] = {pid: (0, 0) for pid in purged_pids}
                for pid, pdir in (x for x in target_prof_entries if x not in purge_prof_entries):
                    pm_p = pdir / "profile_cache_manifest.json"
                    if not pm_p.is_file(): continue
                    pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
                    pm_tables: Dict[str, Any] = pm_doc["tables"] if isinstance(pm_doc.get("tables"), dict) else {}
                    p_comp: Dict[str, Dict[str, Any]] = {}
                    for t in _V3_PROFILE_TABLES:
                        if t in pm_tables or norm_table == t or all_cache:
                            pm_tables[t] = cls._refresh_v3_table_entry(pdir / t, pm_tables.get(t))
                            p_comp[t] = {"complete": int(pm_tables[t]["complete_tiles_count"]), "total": int(pm_tables[t]["total_tiles_count"]), "is_complete_n_of_n": bool(pm_tables[t]["is_complete_n_of_n"])}
                    pm_doc["tables"], pm_doc["updated_at_utc"] = pm_tables, now_iso
                    cls._atomic_write_json(pm_p, pm_doc); manifests_updated.append(pm_p.as_posix())
                    prof_comp_map[pid] = p_comp
                    tr_tiles = pm_tables["transit_isochrones"].get("tiles", {}) if isinstance(pm_tables.get("transit_isochrones"), dict) else {}
                    sh_ok = {k for k, v in sh_tiles_after.items() if isinstance(v, dict) and v.get("status") in ("complete", "partial")}
                    tr_ok = {k for k, v in tr_tiles.items() if isinstance(v, dict) and v.get("status") in ("complete", "partial")}
                    comb = (sh_ok & tr_ok) if (sh_ok and tr_ok) else (sh_ok | tr_ok)
                    c_full = sum(1 for k in comb if (not sh_tiles_after or (isinstance(sh_tiles_after.get(k), dict) and sh_tiles_after[k].get("status") == "complete")) and (not tr_tiles or (isinstance(tr_tiles.get(k), dict) and tr_tiles[k].get("status") == "complete")))
                    v3_iso_counts[pid] = (len(comb), c_full)
                for mp, forced_pid in [(im_p, None)] + [(im_p.parent / "profiles" / f"{pid}.json", pid) for pid, _ in target_prof_entries]:
                    if not mp.is_file(): continue
                    mdoc = json.loads(mp.read_text(encoding="utf-8")); mpid = forced_pid or str(mdoc.get("active_gtfs_profile", "")).strip()
                    if mdoc.get("osm_graph_hash") == osm_graph_hash or mdoc.get("tiles_hash") == tiles_hash:
                        v3_c = dict(mdoc["v3_tables_complete"]) if isinstance(mdoc.get("v3_tables_complete"), dict) else {}
                        if norm_profile is None: v3_c.update(sh_comp)
                        if mpid in prof_comp_map: v3_c.update(prof_comp_map[mpid])
                        if v3_c: mdoc["v3_tables_complete"] = v3_c
                        if (norm_table in (None, "shared_isochrones", "transit_isochrones") or mpid in purged_pids) and mpid in v3_iso_counts:
                            mdoc["isochrones_covered_h3_res6_count"], mdoc["isochrones_complete_h3_res6_count"] = v3_iso_counts[mpid]
                        mdoc["updated_at_utc"] = now_iso
                        cls._atomic_write_json(mp, mdoc); manifests_updated.append(mp.as_posix())
            else:
                if cm_p.is_file():
                    cm_doc = json.loads(cm_p.read_text(encoding="utf-8"))
                    cm_tables = cm_doc["tables"] if isinstance(cm_doc.get("tables"), dict) else {}
                    for t in _V2_SHARED_TABLES:
                        if t in cm_tables or norm_table == t or all_cache:
                            rem = list(list_h3_res6_partitions(cache_dir / t).values()) or ([cache_dir / f"{t}.parquet"] if (cache_dir / f"{t}.parquet").is_file() else [])
                            r_cnt = sum(int(pq.read_metadata(f.as_posix()).num_rows) for f in rem)
                            cm_tables[t] = {"partitions_count": len(rem), "rows": r_cnt, "total_rows": r_cnt, "size_mb": round(sum(f.stat().st_size for f in rem) / (1024.0 * 1024.0), 3)}
                    cm_doc["tables"], cm_doc["updated_at_utc"] = cm_tables, now_iso
                    if isinstance(cm_doc.get("profiles"), dict):
                        for pid, _ in purge_prof_entries: cm_doc["profiles"].pop(pid, None)
                    cls._atomic_write_json(cm_p, cm_doc); manifests_updated.append(cm_p.as_posix())
                iso_stats_by_prof: Dict[str, Tuple[int, int, List[str]]] = {pid: (0, 0, []) for pid, _ in purge_prof_entries}
                for pid, pdir in (x for x in target_prof_entries if x not in purge_prof_entries):
                    pm_p = pdir / "profile_cache_manifest.json"
                    if not pm_p.is_file(): continue
                    pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
                    pm_tables = pm_doc["tables"] if isinstance(pm_doc.get("tables"), dict) else {}
                    for t in _V2_PROFILE_TABLES:
                        if t not in pm_tables and norm_table != t and not all_cache: continue
                        disk_p = list_h3_res6_partitions(pdir / t)
                        rem = list(disk_p.values()) if disk_p else ([pdir / f"{t}.parquet"] if (pdir / f"{t}.parquet").is_file() else [])
                        r_cnt, entry = sum(int(pq.read_metadata(f.as_posix()).num_rows) for f in rem), (dict(pm_tables[t]) if isinstance(pm_tables.get(t), dict) else {})
                        entry.update({"partitions_count": len(rem), "rows": r_cnt, "total_rows": r_cnt, "size_mb": round(sum(f.stat().st_size for f in rem) / (1024.0 * 1024.0), 3)})
                        if t == "valhalla_isochrones_res9" and isinstance(entry.get("tiles"), dict): entry["tiles"] = {k: v for k, v in entry["tiles"].items() if k in disk_p}
                        pm_tables[t] = entry
                    pm_doc["tables"], pm_doc["updated_at_utc"] = pm_tables, now_iso
                    cls._atomic_write_json(pm_p, pm_doc); manifests_updated.append(pm_p.as_posix())
                    raw_iso = pm_tables.get("valhalla_isochrones_res9"); raw_tm = raw_iso.get("tiles") if isinstance(raw_iso, dict) else None
                    t_meta: Dict[str, Any] = raw_tm if isinstance(raw_tm, dict) else {}
                    cand_tois = sorted({str(x).strip() for m in t_meta.values() if isinstance(m, dict) and isinstance(m.get("covered_tois"), list) for x in m["covered_tois"] if isinstance(x, str) and x.strip()})
                    cov_tois = [ct for ct in cand_tois if f"global.toi_{ct}" in config and all(isinstance(t_meta.get(h), dict) and (t_meta[h].get("status") == "complete" or ct in (t_meta[h].get("covered_tois") or [])) for h in compute_toi_required_h3_res6(config, toi_slug=ct, profile_id_override=pid))]
                    iso_stats_by_prof[pid] = (len(t_meta), sum(1 for m in t_meta.values() if isinstance(m, dict) and m.get("status") == "complete"), cov_tois)
                if norm_table is None or norm_table == "valhalla_isochrones_res9":
                    for mp, forced_pid in [(im_p, None)] + [(im_p.parent / "profiles" / f"{pid}.json", pid) for pid, _ in target_prof_entries]:
                        if not mp.is_file(): continue
                        mdoc = json.loads(mp.read_text(encoding="utf-8")); mpid = forced_pid or str(mdoc.get("active_gtfs_profile", "")).strip()
                        if mdoc.get("tiles_hash") == tiles_hash and mpid in iso_stats_by_prof:
                            mdoc["isochrones_covered_h3_res6_count"], mdoc["isochrones_complete_h3_res6_count"], mdoc["isochrones_coverage_tois"], mdoc["updated_at_utc"] = *iso_stats_by_prof[mpid], now_iso
                            cls._atomic_write_json(mp, mdoc); manifests_updated.append(mp.as_posix())
        res: Dict[str, Any] = {"dry_run": False, "cache_layout": cache_layout, "tiles_hash": tiles_hash, "filters": filters, "removed_files": removed_files, "removed_count": len(removed_files), "freed_mb": freed_mb, "manifests_updated": manifests_updated}
        if osm_graph_hash is not None: res["osm_graph_hash"] = osm_graph_hash
        return res
