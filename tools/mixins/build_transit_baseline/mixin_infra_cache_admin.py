# tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Sequence, Tuple
import h3.api.basic_int as h3_int
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path, valhalla_cache_write_lock
from core.utils.utils_config import resolve_toi_ring_spec
from core.utils.utils_execution import compute_toi_required_h3_res6, list_h3_res6_partitions, resolve_valhalla_cache_paths
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)
_SHARED_TABLES = ("edges_res11_cache", "macro_edges_res9_cache")
_PROFILE_TABLES = ("transit_probes_res9_cache", "valhalla_isochrones_res9")
_ALL_CACHE_TABLES = frozenset(_SHARED_TABLES + _PROFILE_TABLES)


class InfraCacheAdminMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-52] H3 Res 6 Valhalla cache status, selective purge, artifact verification & revision inspection."""

    @classmethod
    def render_infra_cache_status(cls: Any, config: Dict[str, Any], profile_id: Optional[str] = None, toi_name: Optional[str] = None) -> Dict[str, Any]:
        norm_prof = profile_id.strip().strip('"').strip("'") if profile_id and profile_id.strip() else None
        eff_cfg = dict(config, **{"global.active_gtfs_profile": norm_prof}) if norm_prof else config
        ci = resolve_valhalla_cache_paths(eff_cfg)
        th, bh, pid = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"])
        eff_toi = (toi_name or str(eff_cfg["global.active_toi"])).strip().strip('"').strip("'")
        toi_key = f"global.toi_{eff_toi}"; ring_spec = None if toi_key in eff_cfg else resolve_toi_ring_spec(eff_cfg, eff_toi, require_enabled=False, profile_id_override=norm_prof)
        raw_bbox = eff_cfg[toi_key] if toi_key in eff_cfg else (ring_spec["bbox"] if ring_spec is not None else None)
        if raw_bbox is None: logger.error(f"[REG-VAL-11] [GLOBAL-CFG-2] Unknown TOI '{eff_toi}' (missing {toi_key})."); raise KeyError(f"[REG-VAL-11] [GLOBAL-CFG-2] Unknown TOI '{eff_toi}' (missing {toi_key}).")
        ab, cache_dir, pm_p, pm_doc, req_tiles = [float(x) for x in raw_bbox], Path(ci["cache_dir"]), Path(ci["profile_manifest_path"]), {}, (list(ring_spec["h3_res6_tiles"]) if ring_spec is not None else compute_toi_required_h3_res6(eff_cfg, toi_slug=eff_toi))
        if pm_p.is_file():
            try:
                loaded_pm = json.loads(pm_p.read_text(encoding="utf-8"))
                pm_doc = loaded_pm if isinstance(loaded_pm, dict) else {}
            except (OSError, ValueError) as exc:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable profile manifest {pm_p}: {exc}")
        raw_pm_t = pm_doc.get("tables"); pm_tables: Dict[str, Any] = raw_pm_t if isinstance(raw_pm_t, dict) else {}
        raw_iso_e = pm_tables.get("valhalla_isochrones_res9"); raw_tm = raw_iso_e.get("tiles") if isinstance(raw_iso_e, dict) else None
        tiles_meta: Dict[str, Any] = raw_tm if isinstance(raw_tm, dict) else {}
        table_specs = (("edges_res11_cache", "shared", Path(ci["edges_res11_dir"]), Path(ci["edges_res11_path"])), ("macro_edges_res9_cache", "shared", Path(ci["macro_edges_res9_dir"]), Path(ci["macro_edges_res9_path"])), ("transit_probes_res9_cache", "profile", Path(ci["transit_probes_res9_dir"]), Path(ci["transit_probes_res9_path"])), ("valhalla_isochrones_res9", "profile", Path(ci["isochrones_res9_dir"]), Path(ci["isochrones_res9_path"])))
        tables_info: Dict[str, Dict[str, Any]] = {}
        ascii_rows: List[Tuple[str, ...]] = []
        for tname, scope, tdir, legacy_p in table_specs:
            parts = list_h3_res6_partitions(tdir)
            layout, files, p_cnt = (("h3_res6_v2" if any(not p.name.startswith("h3_res6=") for p in parts.values()) else "h3_res6_v1"), list(parts.values()), len(parts)) if parts else (("monolithic", [legacy_p], 1) if legacy_p.is_file() else ("empty", [], 0))
            rows_cnt, size_mb = sum(int(pq.read_metadata(p.as_posix()).num_rows) for p in files), round(sum(p.stat().st_size for p in files) / (1024.0 * 1024.0), 3)
            comp_cnt = sum(1 for t in parts if isinstance(tiles_meta.get(t), dict) and tiles_meta[t].get("status") == "complete") if tname == "valhalla_isochrones_res9" and layout in ("h3_res6_v1", "h3_res6_v2") else 0
            part_cnt = sum(1 for t in parts if isinstance(tiles_meta.get(t), dict) and tiles_meta[t].get("status") == "partial") if tname == "valhalla_isochrones_res9" and layout in ("h3_res6_v1", "h3_res6_v2") else 0
            tables_info[tname] = {"scope": scope, "layout": layout, "partitions": p_cnt, "complete": comp_cnt, "partial": part_cnt, "rows": rows_cnt, "size_mb": size_mb}
            ascii_rows.append((tname, scope, layout, str(p_cnt), str(comp_cnt), str(part_cnt), f"{rows_cnt:,}", f"{size_mb:.3f}"))
        iso_layout, iso_parts, missing_tiles = tables_info["valhalla_isochrones_res9"]["layout"], list_h3_res6_partitions(Path(ci["isochrones_res9_dir"])), []
        if iso_layout in ("h3_res6_v1", "h3_res6_v2"):
            for t_hex in req_tiles:
                tm = tiles_meta.get(t_hex) if t_hex in iso_parts else None
                t_st, raw_ct = (str(tm.get("status", "")).strip(), tm.get("covered_tois")) if isinstance(tm, dict) else ("", None)
                t_cov = [str(x).strip() for x in (raw_ct if isinstance(raw_ct, list) else []) if isinstance(x, str) and x.strip()]
                if not (t_st == "complete" or (t_st == "partial" and (eff_toi in t_cov or any(f"global.toi_{ct}" in eff_cfg and len(eff_cfg[f"global.toi_{ct}"]) == 4 and float(eff_cfg[f"global.toi_{ct}"][0]) <= ab[0] and float(eff_cfg[f"global.toi_{ct}"][1]) <= ab[1] and float(eff_cfg[f"global.toi_{ct}"][2]) >= ab[2] and float(eff_cfg[f"global.toi_{ct}"][3]) >= ab[3] for ct in t_cov)))):
                    missing_tiles.append(t_hex)
            covered_cnt = len(req_tiles) - len(missing_tiles)
        elif iso_layout == "monolithic":
            im_p = Path(str(eff_cfg["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            im_doc: Dict[str, Any] = json.loads(im_p.read_text(encoding="utf-8")) if im_p.is_file() else {}
            raw_im_cov = im_doc.get("isochrones_coverage_tois"); cov_tois = [str(x).strip() for x in (raw_im_cov if isinstance(raw_im_cov, list) else []) if isinstance(x, str) and x.strip()]
            mono_ok = eff_toi in cov_tois or any(f"global.toi_{ct}" in eff_cfg and len(eff_cfg[f"global.toi_{ct}"]) == 4 and float(eff_cfg[f"global.toi_{ct}"][0]) <= ab[0] and float(eff_cfg[f"global.toi_{ct}"][1]) <= ab[1] and float(eff_cfg[f"global.toi_{ct}"][2]) >= ab[2] and float(eff_cfg[f"global.toi_{ct}"][3]) >= ab[3] for ct in cov_tois)
            covered_cnt, missing_tiles = (len(req_tiles), []) if mono_ok else (0, list(req_tiles))
        else:
            covered_cnt, missing_tiles = 0, list(req_tiles)
        cache_layout = "h3_res6_v2" if (any(v["layout"] == "h3_res6_v2" for v in tables_info.values()) or pm_doc.get("cache_layout") == "h3_res6_v2") else ("h3_res6_v1" if (any(v["layout"] == "h3_res6_v1" for v in tables_info.values()) or pm_doc.get("cache_layout") == "h3_res6_v1") else ("monolithic" if any(v["layout"] == "monolithic" for v in tables_info.values()) else "empty"))
        profiles = sorted({re.sub(r"__[0-9a-f]{8,}$", "", d.name) for d in (cache_dir / "profiles").iterdir() if d.is_dir()}) if (cache_dir / "profiles").is_dir() else []
        print(f"=== 🗂️ VALHALLA CACHE STATUS ({cache_layout}) ===\ntiles_hash={th} | gtfs_bundle_hash={bh} | profile_id={pid} | TOI={eff_toi}: {covered_cnt}/{len(req_tiles)} covered | profiles={profiles}\n" + format_ascii_table(("Table", "Scope", "Layout", "Partitions", "Complete", "Partial", "Rows", "Size_MB"), ascii_rows))
        if missing_tiles: print(f"Missing H3 Res 6 tiles ({len(missing_tiles)}): {', '.join(missing_tiles)}")
        return {"tiles_hash": th, "gtfs_bundle_hash": bh, "profile_id": pid, "cache_layout": cache_layout, "toi": eff_toi, "required_tiles_count": len(req_tiles), "covered_tiles_count": covered_cnt, "missing_tiles": missing_tiles, "tables": tables_info, "profiles": profiles}

    @classmethod
    def purge_infra_cache_selective(cls: Any, config: Dict[str, Any], h3_res6_list: Optional[Sequence[str]] = None, profile_id: Optional[str] = None, table_name: Optional[str] = None, all_cache: bool = False, dry_run: bool = False) -> Dict[str, Any]:
        raw_items = [h3_res6_list] if isinstance(h3_res6_list, str) else list(h3_res6_list or [])
        norm_tiles: List[str] = []
        for tok in (s.strip().lower() for item in raw_items for s in str(item).split(",") if s.strip()):
            try:
                c_int = h3_int.str_to_int(tok)
            except ValueError as exc:
                logger.error(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}': {exc}"); raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}': {exc}") from exc
            if not h3_int.is_valid_cell(c_int) or h3_int.get_resolution(c_int) != 6:
                logger.error(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}' (expected resolution 6)."); raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 cell '{tok}' (expected resolution 6).")
            if tok not in norm_tiles: norm_tiles.append(tok)
        norm_profile = profile_id.strip().strip('"').strip("'") if profile_id and profile_id.strip() else None
        norm_table = table_name.strip().strip('"').strip("'") if table_name and table_name.strip() else None
        if norm_table is not None and norm_table not in _ALL_CACHE_TABLES:
            logger.error(f"[REG-VAL-11] Unknown cache table '{norm_table}'."); raise ValueError(f"[REG-VAL-11] Unknown cache table '{norm_table}'.")
        if not all_cache and not norm_tiles and not norm_profile and not norm_table:
            logger.error("[REG-VAL-11] Selective cache purge requires at least one filter (h3_res6, profile, table) or explicit --all."); raise ValueError("[REG-VAL-11] Selective cache purge requires at least one filter (h3_res6, profile, table) or explicit --all.")
        ci = resolve_valhalla_cache_paths(config)
        cache_dir, tiles_hash, filters = Path(ci["cache_dir"]), str(ci["tiles_hash"]), {"h3_res6": norm_tiles, "profile": norm_profile, "table": norm_table, "all": bool(all_cache)}
        with infra_swap_lock(resolve_infra_swap_lock_path(config), exclusive=True), valhalla_cache_write_lock(cache_dir):
            profs_root = cache_dir / "profiles"
            target_prof_entries: List[Tuple[str, Path]] = [(re.sub(r"__[0-9a-f]{8,}$", "", d.name), d) for d in sorted(profs_root.iterdir()) if d.is_dir() and (norm_profile is None or d.name == norm_profile or re.sub(r"__[0-9a-f]{8,}$", "", d.name) == norm_profile)] if profs_root.is_dir() else []
            to_remove_map: Dict[str, Path] = {}
            purge_prof_entries: List[Tuple[str, Path]] = []
            scope_dirs: List[Tuple[Path, str]] = [(cache_dir, t) for t in _SHARED_TABLES if norm_profile is None and (norm_table is None or norm_table == t)]
            if norm_profile is not None and not norm_tiles and norm_table is None:
                for pid, pdir in target_prof_entries:
                    purge_prof_entries.append((pid, pdir)); to_remove_map.update({p.as_posix(): p for p in sorted(f for f in pdir.rglob("*") if f.is_file())})
            else:
                scope_dirs.extend((pdir, t) for _, pdir in target_prof_entries for t in _PROFILE_TABLES if norm_table is None or norm_table == t)
            for base_d, t in scope_dirs:
                disk_t = list_h3_res6_partitions(base_d / t); cands = [disk_t[h] for h in norm_tiles if h in disk_t] if norm_tiles else (list(disk_t.values()) + [base_d / f"{t}.parquet"])
                to_remove_map.update({p.as_posix(): p for p in cands if p.is_file()})
            to_remove = [to_remove_map[k] for k in sorted(to_remove_map)]
            freed_mb, removed_files = round(sum(p.stat().st_size for p in to_remove) / (1024.0 * 1024.0), 3), [p.relative_to(cache_dir).as_posix() for p in to_remove]
            if dry_run: return {"dry_run": True, "tiles_hash": tiles_hash, "filters": filters, "removed_files": removed_files, "removed_count": len(removed_files), "freed_mb": freed_mb, "manifests_updated": []}
            for p in to_remove: p.unlink(missing_ok=True)
            for _, pdir in purge_prof_entries: shutil.rmtree(pdir, ignore_errors=True)
            now_iso, manifests_updated, cm_p = datetime.now(timezone.utc).isoformat(), [], cache_dir / "cache_manifest.json"
            if cm_p.is_file():
                cm_doc = json.loads(cm_p.read_text(encoding="utf-8"))
                cm_tables: Dict[str, Any] = cm_doc["tables"] if isinstance(cm_doc.get("tables"), dict) else {}
                for t in _SHARED_TABLES:
                    if t in cm_tables or norm_table == t or all_cache:
                        rem = list(list_h3_res6_partitions(cache_dir / t).values()) or ([cache_dir / f"{t}.parquet"] if (cache_dir / f"{t}.parquet").is_file() else [])
                        r_cnt = sum(int(pq.read_metadata(f.as_posix()).num_rows) for f in rem)
                        cm_tables[t] = {"partitions_count": len(rem), "rows": r_cnt, "total_rows": r_cnt, "size_mb": round(sum(f.stat().st_size for f in rem) / (1024.0 * 1024.0), 3)}
                cm_doc["tables"], cm_doc["updated_at_utc"] = cm_tables, now_iso
                if isinstance(cm_doc.get("profiles"), dict):
                    for pid, _ in purge_prof_entries: cm_doc["profiles"].pop(pid, None)
                tmp_cm = cm_p.parent / f".{cm_p.name}.tmp.{os.getpid()}"; tmp_cm.write_text(json.dumps(cm_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"); os.replace(tmp_cm, cm_p); manifests_updated.append(cm_p.as_posix())
            iso_stats_by_prof: Dict[str, Tuple[int, int, List[str]]] = {pid: (0, 0, []) for pid, _ in purge_prof_entries}
            for pid, pdir in (x for x in target_prof_entries if x not in purge_prof_entries):
                pm_p = pdir / "profile_cache_manifest.json"
                if not pm_p.is_file(): continue
                pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
                pm_tables: Dict[str, Any] = pm_doc["tables"] if isinstance(pm_doc.get("tables"), dict) else {}
                for t in _PROFILE_TABLES:
                    if t not in pm_tables and norm_table != t and not all_cache: continue
                    disk_p = list_h3_res6_partitions(pdir / t)
                    rem = list(disk_p.values()) if disk_p else ([pdir / f"{t}.parquet"] if (pdir / f"{t}.parquet").is_file() else [])
                    r_cnt, entry = sum(int(pq.read_metadata(f.as_posix()).num_rows) for f in rem), (dict(pm_tables[t]) if isinstance(pm_tables.get(t), dict) else {})
                    entry.update({"partitions_count": len(rem), "rows": r_cnt, "total_rows": r_cnt, "size_mb": round(sum(f.stat().st_size for f in rem) / (1024.0 * 1024.0), 3)})
                    if t == "valhalla_isochrones_res9" and isinstance(entry.get("tiles"), dict): entry["tiles"] = {k: v for k, v in entry["tiles"].items() if k in disk_p}
                    pm_tables[t] = entry
                pm_doc["tables"], pm_doc["updated_at_utc"] = pm_tables, now_iso
                tmp_pm = pm_p.parent / f".{pm_p.name}.tmp.{os.getpid()}"; tmp_pm.write_text(json.dumps(pm_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"); os.replace(tmp_pm, pm_p); manifests_updated.append(pm_p.as_posix())
                raw_iso = pm_tables.get("valhalla_isochrones_res9"); raw_tm = raw_iso.get("tiles") if isinstance(raw_iso, dict) else None
                t_meta: Dict[str, Any] = raw_tm if isinstance(raw_tm, dict) else {}
                cand_tois = sorted({str(x).strip() for m in t_meta.values() if isinstance(m, dict) and isinstance(m.get("covered_tois"), list) for x in m["covered_tois"] if isinstance(x, str) and x.strip()})
                cov_tois = [ct for ct in cand_tois if f"global.toi_{ct}" in config and all(isinstance(t_meta.get(h), dict) and (t_meta[h].get("status") == "complete" or ct in (t_meta[h].get("covered_tois") or [])) for h in compute_toi_required_h3_res6(config, toi_slug=ct, profile_id_override=pid))]
                iso_stats_by_prof[pid] = (len(t_meta), sum(1 for m in t_meta.values() if isinstance(m, dict) and m.get("status") == "complete"), cov_tois)
            im_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            if norm_table is None or norm_table == "valhalla_isochrones_res9":
                for mp, forced_pid in [(im_p, None)] + [(im_p.parent / "profiles" / f"{pid}.json", pid) for pid, _ in target_prof_entries]:
                    if mp.is_file():
                        mdoc = json.loads(mp.read_text(encoding="utf-8"))
                        mpid = forced_pid or str(mdoc.get("active_gtfs_profile", "")).strip()
                        if mdoc.get("tiles_hash") == tiles_hash and mpid in iso_stats_by_prof:
                            mdoc["isochrones_covered_h3_res6_count"], mdoc["isochrones_complete_h3_res6_count"], mdoc["isochrones_coverage_tois"], mdoc["updated_at_utc"] = *iso_stats_by_prof[mpid], now_iso
                            tmp_mp = mp.parent / f".{mp.name}.tmp.{os.getpid()}"; tmp_mp.write_text(json.dumps(mdoc, indent=2, sort_keys=True) + "\n", encoding="utf-8"); os.replace(tmp_mp, mp); manifests_updated.append(mp.as_posix())
        return {"dry_run": False, "tiles_hash": tiles_hash, "filters": filters, "removed_files": removed_files, "removed_count": len(removed_files), "freed_mb": freed_mb, "manifests_updated": manifests_updated}

    @staticmethod
    def verify_profile_cache_artifacts(cache_dir: Path, profile_id: str, expected_tiles_hash: Optional[str] = None, expected_bundle_hash: Optional[str] = None) -> Dict[str, Any]:
        profs_root = Path(cache_dir) / "profiles"
        v2_cand = profs_root / f"{profile_id}__{expected_bundle_hash}" if expected_bundle_hash else next((d for d in sorted(profs_root.glob(f"{profile_id}__*")) if d.is_dir() and re.search(r"__[0-9a-f]{8,}$", d.name)), None)
        prof_dir = v2_cand if (v2_cand is not None and v2_cand.is_dir()) else (profs_root / profile_id)
        pm_p = prof_dir / "profile_cache_manifest.json"
        if not pm_p.is_file(): logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: {pm_p}"); raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: {pm_p}")
        try: pm_doc = json.loads(pm_p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}: {exc}"); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}: {exc}") from exc
        if not isinstance(pm_doc, dict) or pm_doc.get("profile_id") != profile_id or (expected_tiles_hash is not None and pm_doc.get("tiles_hash") != expected_tiles_hash) or (expected_bundle_hash is not None and pm_doc.get("gtfs_bundle_hash") != expected_bundle_hash):
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}"); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid profile_cache_manifest.json ({pm_p}) for {profile_id}")
        iso_dir, iso_mono = prof_dir / "valhalla_isochrones_res9", prof_dir / "valhalla_isochrones_res9.parquet"
        parts = list_h3_res6_partitions(iso_dir)
        layout = ("h3_res6_v2" if any(not p.name.startswith("h3_res6=") for p in parts.values()) else "h3_res6_v1") if parts else ("monolithic" if iso_mono.is_file() else "")
        items: List[Any] = list(parts.items()) if parts else ([(None, iso_mono)] if iso_mono.is_file() else [])
        if not items: logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6 partitions in {iso_dir} and missing {iso_mono}"); raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: no h3_res6 partitions in {iso_dir} and missing {iso_mono}")
        raw_iso = pm_doc["tables"].get("valhalla_isochrones_res9") if isinstance(pm_doc.get("tables"), dict) else None
        tiles_meta: Dict[str, Any] = raw_iso["tiles"] if isinstance(raw_iso, dict) and isinstance(raw_iso.get("tiles"), dict) else {}
        total_rows = 0
        for tile_hex, p in items:
            try: meta = pq.read_metadata(p.as_posix())
            except (OSError, pa.ArrowInvalid) as exc:
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] Corrupted isochrones Parquet {p}: {exc}"); raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-52] Corrupted isochrones Parquet {p}: {exc}") from exc
            nrows, t_m = int(meta.num_rows), (tiles_meta.get(tile_hex) if tile_hex is not None else None)
            if tile_hex is not None and nrows == 0 and int(meta.num_row_groups) == 0 and int(meta.num_columns) > 0 and isinstance(t_m, dict) and t_m.get("status") == "complete" and "rows" in t_m and int(t_m["rows"]) == 0: continue
            codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
            if nrows <= 0 or codec != "ZSTD":
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-52] {'Empty isochrones' if nrows <= 0 else 'Non-ZSTD isochrones'} Parquet {p} (rows={nrows}, compression={codec})."); raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] {'Empty isochrones' if nrows <= 0 else 'Non-ZSTD isochrones'} Parquet {p} (rows={nrows}, compression={codec}).")
            total_rows += nrows
        if total_rows <= 0: logger.error("[REG-VAL-11] [GLOBAL-ARC-52] Empty isochrones profile cache (total_rows=0)."); raise ValueError("[REG-VAL-11] [GLOBAL-ARC-52] Empty isochrones profile cache (total_rows=0).")
        return {"layout": layout, "profile_id": profile_id, "partitions_count": len(items), "total_rows": total_rows, "manifest": pm_doc}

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
