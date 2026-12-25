# tools/mixins/build_transit_baseline/mixin_infra_lifecycle.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.utils_execution import resolve_valhalla_cache_dir_names, resolve_valhalla_cache_paths, resolve_valhalla_v3_cache_paths

logger = logging.getLogger(__name__)


class InfraLifecycleMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-52] infra_v3 status, health check, zero-downtime promote & O(1) revision rollback."""

    @classmethod
    def render_infra_status(cls: Any, config: Dict[str, Any]) -> Dict[str, Any]:
        ci, v3 = resolve_valhalla_cache_paths(config), resolve_valhalla_v3_cache_paths(config)
        lh, bh, pid, osm_h = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"]), str(v3["osm_graph_hash"])
        manifest_p, tiles_base = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'")), Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        tb_dir, active_link = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / bh, tiles_base / "active"
        active_target = os.readlink(active_link) if active_link.is_symlink() else "MISSING"
        mdoc: Dict[str, Any] = json.loads(manifest_p.read_text(encoding="utf-8")) if manifest_p.is_file() else {}
        ok_v3 = mdoc.get("schema_version") == "infra_v3" and mdoc.get("tiles_hash") == lh and mdoc.get("gtfs_bundle_hash") == bh and mdoc.get("active_gtfs_profile") == pid
        manifest_status = "MISSING" if not manifest_p.is_file() else ("OK" if ok_v3 else "HASH_MISMATCH")
        rev_id, prev_rev_id = str(mdoc.get("revision_id") or "NONE"), str(mdoc.get("previous_revision_id") or "NONE")
        raw_v3t = mdoc.get("v3_tables_complete")
        v3_tables_str = (("OK (" if all(isinstance(v, dict) and v.get("is_complete_n_of_n") for v in raw_v3t.values()) else "INCOMPLETE (") + ", ".join(f"{k}={v.get('complete', 0)}/{v.get('total', 0)}" for k, v in sorted(raw_v3t.items()) if isinstance(v, dict)) + ")") if isinstance(raw_v3t, dict) and raw_v3t else "NONE"
        try:
            hc = cls.check_valhalla_multimodal_health(config, check_http=True, quiet_errors=True)
            health_status = "OK (" + ", ".join(f"{u}: {v['multimodal_time_s']:.0f}s" for u, v in sorted(hc["endpoints"].items())) + ")"
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            err_msg = " ".join(str(exc).split())
            health_status = f"UNHEALTHY ({err_msg[:105]}...)" if len(err_msg) > 108 else f"UNHEALTHY ({err_msg})"
        summary_rows: List[Tuple[str, ...]] = [
            ("live_tiles_hash", lh), ("live_osm_graph_hash", osm_h), ("live_gtfs_bundle_hash", bh), ("active_gtfs_profile", pid), ("cache_layout", str(mdoc.get("cache_layout", "monolithic"))),
            ("v3_tables_complete", v3_tables_str), ("manifest_path", f"{manifest_p.as_posix()} [{manifest_status}]"), ("manifest_revision_id", rev_id),
            ("previous_revision_id", prev_rev_id), ("manifest_producer_run", str(mdoc.get("producer_run_id", "NONE"))),
            ("isochrones_tois", ", ".join(mdoc.get("isochrones_coverage_tois", [])) or "NONE"),
            ("active_symlink", f"{active_link.as_posix()} -> {active_target}"), ("valhalla_http_health", health_status),
        ]
        pq_files = [pf for d in (tb_dir, ci["cache_dir"], ci["profile_cache_dir"]) if isinstance(d, Path) and d.is_dir() for pf in sorted(d.glob("*.parquet"))]
        pq_rows: List[Tuple[str, ...]] = [
            (pf.as_posix(), f"{int(pq.read_metadata(pf.as_posix()).num_rows):,}", f"{pf.stat().st_size / (1024.0 * 1024.0):.3f}")
            for pf in pq_files
        ]
        print("=== 🏗️ GEO-ETL INFRA STATUS (infra_v3) ===\n" + format_ascii_table(("Component", "State"), summary_rows))
        if pq_rows:
            print("\n--- Compiled Infra Parquets (pyarrow.parquet.read_metadata) ---\n" + format_ascii_table(("Parquet Path", "Rows", "Size_MB"), pq_rows))
        return {"live_tiles_hash": lh, "live_graph_hash": lh, "live_osm_graph_hash": osm_h, "live_gtfs_bundle_hash": bh, "active_gtfs_profile": pid, "v3_tables_complete": v3_tables_str, "manifest_status": manifest_status, "revision_id": rev_id, "previous_revision_id": prev_rev_id, "active_target": active_target, "health_status": health_status, "parquets": len(pq_rows)}

    @classmethod
    def run_infra_check(cls: Any, config: Dict[str, Any], offline: bool = False) -> Dict[str, Any]:
        ci, v3 = resolve_valhalla_cache_paths(config), resolve_valhalla_v3_cache_paths(config)
        lh, bh, pid, osm_h = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"]), str(v3["osm_graph_hash"])
        manifest_p, tiles_base = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'")), Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        tb_dir, active_link = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / bh, tiles_base / "active"
        tb_mp, tiles_mp = tb_dir / "transit_baseline_manifest.json", tiles_base / lh / "valhalla_tiles_manifest.json"
        errs: List[str] = []
        md: Dict[str, Any] = {}
        if not manifest_p.is_file(): errs.append(f"Missing infra_manifest.json: {manifest_p}")
        else:
            md = json.loads(manifest_p.read_text(encoding="utf-8"))
            if md.get("schema_version") != "infra_v3" or md.get("tiles_hash") != lh or md.get("graph_hash") != lh or md.get("gtfs_bundle_hash") != bh or md.get("active_gtfs_profile") != pid:
                errs.append(f"infra_manifest infra_v3 mismatch (expected {pid}/{lh}/{bh})")
        if not active_link.is_symlink() or os.readlink(active_link) != lh:
            errs.append(f"active symlink mismatch: {os.readlink(active_link) if active_link.is_symlink() else 'MISSING'} != {lh}")
        if not tiles_mp.is_file(): errs.append(f"Missing valhalla_tiles_manifest.json: {tiles_mp}")
        else:
            td = json.loads(tiles_mp.read_text(encoding="utf-8"))
            if not isinstance(td, dict) or (td.get("tiles_hash") or td.get("graph_hash")) != lh: errs.append(f"valhalla_tiles_manifest tiles_hash/graph_hash != live={lh}")
        if not tb_mp.is_file(): errs.append(f"Missing transit_baseline_manifest.json: {tb_mp}")
        else:
            try:
                tbd = json.loads(tb_mp.read_text(encoding="utf-8"))
                if not isinstance(tbd, dict) or tbd.get("gtfs_bundle_hash") != bh: errs.append(f"transit_baseline_manifest gtfs_bundle_hash != live={bh}")
            except (OSError, ValueError) as exc: errs.append(f"Invalid transit_baseline_manifest.json: {exc}")
        for pf in (sorted(tb_dir.glob("*.parquet")) if tb_dir.is_dir() else []):
            meta = pq.read_metadata(pf.as_posix())
            codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
            if codec != "ZSTD": errs.append(f"Non-ZSTD compression on {pf.name}: {codec}")
        is_v3 = md.get("v3_cache_layout") == "h3_res6_v3" or md.get("cache_layout") == "h3_res6_v3" or (not md and Path(v3["manifest_path"]).is_file())
        if is_v3:
            if md and md.get("osm_graph_hash") != osm_h: errs.append(f"infra_manifest osm_graph_hash != live={osm_h}")
            md_arts: Dict[str, Any] = md["active_artifacts"] if isinstance(md.get("active_artifacts"), dict) else {}
            eff_cdir = Path(str(md_arts.get("valhalla_v3_cache") or v3["cache_dir"]))
            cm_p = eff_cdir / "cache_manifest.json"
        else:
            eff_cdir, cm_p = Path(ci["cache_dir"]), Path(ci["manifest_path"])
        if not cm_p.is_file(): errs.append(f"Missing cache_manifest.json: {cm_p}")
        else:
            cmd = json.loads(cm_p.read_text(encoding="utf-8"))
            if (cmd.get("graph_fingerprint") or cmd.get("tiles_hash")) != lh: errs.append(f"cache_manifest graph_fingerprint != live={lh}")
            if is_v3 and cmd.get("osm_graph_hash") != osm_h: errs.append(f"cache_manifest osm_graph_hash != live={osm_h}")
        try: cls.verify_profile_cache_artifacts(eff_cdir, pid, expected_tiles_hash=lh, expected_bundle_hash=bh)
        except (FileNotFoundError, ValueError, RuntimeError) as exc: errs.append(str(exc))
        if errs:
            tagged_msg = "[REG-VAL-06] [GLOBAL-ARC-52] Infra check failed: " + " ; ".join(errs)
            logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        hc = cls.check_valhalla_multimodal_health(config, check_http=not offline)
        logger.info(f"[REG-VAL-06] [GLOBAL-ARC-52] Infra check OK (profile={pid}, tiles={lh}, bundle={bh}, offline={offline}).")
        return {"tiles_hash": lh, "graph_hash": lh, "osm_graph_hash": osm_h, "gtfs_bundle_hash": bh, "profile_id": pid, "offline": bool(offline), "health": hc}

    @classmethod
    def promote_infra_profile(cls: Any, config: Dict[str, Any], target_profile_or_rev: str, skip_docker_recreate: Optional[bool] = None) -> Dict[str, Any]:
        from core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap import InfraAtomicSwapMixin

        target = str(target_profile_or_rev).strip().strip('"').strip("'")
        if not target: raise ValueError("[REG-VAL-11] [GLOBAL-ARC-52] Target profile_id or revision_id must not be empty.")
        manifest_path = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        manifests_dir = manifest_path.parent
        if target.startswith("REV_"):
            src_p = manifests_dir / "revisions" / f"{target[:-5] if target.endswith('.json') else target}.json"
            if not src_p.is_file(): raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing revision manifest: {src_p}")
            tdoc = json.loads(src_p.read_text(encoding="utf-8"))
            prof = resolve_active_gtfs_profile(config, profile_id_override=str(tdoc.get("active_gtfs_profile", "")).strip())
        else:
            prof = resolve_active_gtfs_profile(config, profile_id_override=target)
            src_p = manifests_dir / "profiles" / f"{prof['profile_id']}.json"
            if not src_p.is_file(): raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing profile manifest: {src_p}")
            tdoc = json.loads(src_p.read_text(encoding="utf-8"))
        tpid, t_th, t_bh, t_bnd = str(prof["profile_id"]), str(tdoc.get("tiles_hash") or tdoc.get("graph_hash") or "").strip(), str(tdoc.get("gtfs_bundle_hash") or "").strip(), str(tdoc.get("osm_bundle_id") or prof["osm_bundle_id"]).strip()
        if not isinstance(tdoc, dict) or tdoc.get("schema_version") != "infra_v3" or not t_th or not t_bh:
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid or incomplete infra_v3 manifest: {src_p}")
        gp_base, tb_base = Path(str(config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'")), Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
        tl_base, vc_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'")), Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
        compose_f, services = str(config["infra_swap_and_healthcheck.compose_file"]).strip().strip('"').strip("'"), [str(s).strip() for s in config["infra_swap_and_healthcheck.valhalla_services"]]
        w_max, r_int = int(config["infra_swap_and_healthcheck.health_wait_max_sec"]), int(config["infra_swap_and_healthcheck.health_retry_interval_sec"])
        eff_skip, active_link = (bool(config["infra_swap_and_healthcheck.skip_docker_recreate"]) if skip_docker_recreate is None else bool(skip_docker_recreate)), tl_base / "active"
        with infra_swap_lock(resolve_infra_swap_lock_path(config), exclusive=True):
            req_files = (tl_base / t_th / "valhalla_tiles.tar", tl_base / t_th / "valhalla.json", tl_base / t_th / "valhalla_tiles_manifest.json", tb_base / t_bh / "transit_baseline_manifest.json", tb_base / t_bh / "transit_stop_baseline.parquet", tb_base / t_bh / "transit_route_baseline.parquet")
            for req_p in req_files:
                if not req_p.is_file():
                    tagged_msg = f"[REG-VAL-11] [GLOBAL-ARC-52] Missing target artifact: {req_p}"; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            c_name, p_name = resolve_valhalla_cache_dir_names(t_bnd, t_th, tpid, t_bh)
            t_cdir = (vc_base / c_name) if ((vc_base / c_name).is_dir() or not (vc_base / t_th).is_dir()) else (vc_base / t_th)
            t_pdir = (t_cdir / "profiles" / p_name) if ((t_cdir / "profiles" / p_name).is_dir() or not (t_cdir / "profiles" / tpid).is_dir()) else (t_cdir / "profiles" / tpid)
            is_v3 = tdoc.get("v3_cache_layout") == "h3_res6_v3" or tdoc.get("cache_layout") == "h3_res6_v3"
            t_arts: Dict[str, Any] = tdoc["active_artifacts"] if isinstance(tdoc.get("active_artifacts"), dict) else {}
            v3_cdir: Optional[Path] = Path(str(t_arts["valhalla_v3_cache"])) if t_arts.get("valhalla_v3_cache") else None
            v3_pdir: Optional[Path] = Path(str(t_arts["valhalla_v3_profile_cache"])) if t_arts.get("valhalla_v3_profile_cache") else None
            if is_v3:
                t_osm = str(tdoc.get("osm_graph_hash") or "").strip() or str(resolve_valhalla_v3_cache_paths(dict(config, **{"global.active_gtfs_profile": tpid}))["osm_graph_hash"])
                if v3_cdir is None: v3_cdir = vc_base / f"{t_bnd}__{t_osm}"
                if v3_pdir is None: v3_pdir = v3_cdir / "profiles" / p_name
            cls.verify_profile_cache_artifacts(v3_cdir if (is_v3 and v3_cdir is not None) else t_cdir, tpid, expected_tiles_hash=t_th, expected_bundle_hash=t_bh)
            prev_t = os.readlink(active_link) if active_link.is_symlink() else None
            cdoc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            prev_rev: Optional[str] = cdoc["revision_id"].strip() if isinstance(cdoc, dict) and isinstance(cdoc.get("revision_id"), str) and cdoc["revision_id"].strip() else None
            tiles_changed, docker_recreated = (prev_t != t_th), False
            InfraAtomicSwapMixin.atomic_swap_symlink(active_link, t_th)
            try:
                if tiles_changed and not eff_skip:
                    InfraAtomicSwapMixin.run_docker_compose_recreate(compose_f, services)
                    docker_recreated = True
                hc_res = InfraAtomicSwapMixin.poll_valhalla_multimodal_health(dict(config, **{"global.active_gtfs_profile": tpid}), w_max, r_int)
            except Exception as exc:
                if tiles_changed and prev_t is not None:
                    InfraAtomicSwapMixin.atomic_swap_symlink(active_link, prev_t)
                    if not eff_skip:
                        try: InfraAtomicSwapMixin.run_docker_compose_recreate(compose_f, services)
                        except (RuntimeError, OSError) as rb_exc: logger.warning(f"[REG-VAL-06] [GLOBAL-ARC-52] Rollback docker recreate warning: {rb_exc}")
                tagged_msg = f"[REG-VAL-06] [GLOBAL-ARC-52] Promote failed for {target} (rolled_back_to={prev_t}): {exc}"; logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
            now_utc, rev_dir, prof_dir = datetime.now(timezone.utc), manifests_dir / "revisions", manifests_dir / "profiles"
            rev_dir.mkdir(parents=True, exist_ok=True); prof_dir.mkdir(parents=True, exist_ok=True)
            base_rev, new_rev, seq = f"REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{tpid}_{t_th}", f"REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{tpid}_{t_th}", 1
            while (rev_dir / f"{new_rev}.json").exists(): new_rev, seq = f"{base_rev}_{seq}", seq + 1
            new_arts: Dict[str, str] = {"gtfs_patched": (gp_base / t_bh).as_posix(), "transit_baseline": (tb_base / t_bh).as_posix(), "valhalla_tiles": (tl_base / t_th).as_posix(), "valhalla_tiles_active": active_link.as_posix(), "valhalla_tiles_tar": (active_link / "valhalla_tiles.tar").as_posix(), "valhalla_cache": t_cdir.as_posix(), "valhalla_profile_cache": t_pdir.as_posix()}
            if v3_cdir is not None: new_arts["valhalla_v3_cache"] = v3_cdir.as_posix()
            if v3_pdir is not None: new_arts["valhalla_v3_profile_cache"] = v3_pdir.as_posix()
            infra_0_30_rid = str(tdoc.get("infra_0_30_run_id") or "").strip()
            for mp in (() if infra_0_30_rid else (tl_base / t_th / "valhalla_tiles_manifest.json", tb_base / t_bh / "transit_baseline_manifest.json", gp_base / t_bh / "gtfs_patched_manifest.json")):
                m_raw = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
                if isinstance(m_raw, dict) and str(m_raw.get("producer_run_id") or "").strip():
                    infra_0_30_rid = str(m_raw["producer_run_id"]).strip(); break
            ndoc = dict({k: v for k, v in tdoc.items() if k != "infra_0_30_run_id"}, **{"schema_version": "infra_v3", "revision_id": new_rev, "previous_revision_id": prev_rev, "active_gtfs_profile": tpid, "gtfs_bundle_hash": t_bh, "tiles_hash": t_th, "graph_hash": t_th, "transit_reference_date": str(prof["transit_reference_date"]), "transit_reference_time": str(prof["transit_reference_time"]), "updated_at_utc": now_utc.isoformat(), "promoted_from": target, "active_artifacts": new_arts})
            if infra_0_30_rid: ndoc["infra_0_30_run_id"] = infra_0_30_rid
            payload = json.dumps(ndoc, indent=2, sort_keys=True) + "\n"
            for out_p in (rev_dir / f"{new_rev}.json", prof_dir / f"{tpid}.json", manifest_path):
                tmp_p = out_p.parent / f".{out_p.name}.tmp.{os.getpid()}"
                try: tmp_p.write_text(payload, encoding="utf-8"); os.replace(tmp_p, out_p)
                except Exception as exc:
                    tmp_p.unlink(missing_ok=True)
                    tagged_msg = f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Failed writing {out_p}: {exc}"; logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
        logger.info(f"[REG-VAL-11] [GLOBAL-ARC-52] Promoted profile={tpid} rev={new_rev} (docker_recreated={docker_recreated}).")
        return {"action": "promote", "profile_id": tpid, "tiles_hash": t_th, "gtfs_bundle_hash": t_bh, "revision_id": new_rev, "previous_revision_id": prev_rev, "previous_tiles_hash": prev_t, "docker_recreated": docker_recreated, "health_endpoints": hc_res["endpoints"]}

    @classmethod
    def rollback_infra_revision(cls: Any, config: Dict[str, Any], revision_id: Optional[str] = None, skip_docker_recreate: Optional[bool] = None) -> Dict[str, Any]:
        raw_rev = str(revision_id).strip().strip('"').strip("'") if revision_id is not None else ""
        if not raw_rev:
            mp = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            if not mp.is_file():
                raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-52] Missing active infra_manifest.json: {mp}")
            cdoc = json.loads(mp.read_text(encoding="utf-8"))
            prev_rev = cdoc.get("previous_revision_id") if isinstance(cdoc, dict) else None
            if not isinstance(prev_rev, str) or not prev_rev.strip():
                raise ValueError("[REG-VAL-11] [GLOBAL-ARC-52] Cannot rollback: no previous_revision_id recorded in infra_manifest.json.")
            target_rev = prev_rev.strip()
        else:
            target_rev = raw_rev[:-5] if raw_rev.endswith(".json") else raw_rev
            if not target_rev.startswith("REV_"):
                raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-52] Invalid revision_id '{target_rev}': must start with 'REV_'.")
        res = cls.promote_infra_profile(config, target_rev, skip_docker_recreate=skip_docker_recreate)
        res["action"], res["rolled_back_to_revision"] = "rollback", target_rev
        return res
