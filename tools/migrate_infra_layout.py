# tools/migrate_infra_layout.py

import argparse, hashlib, json, logging, os, shutil, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
from tools.base_tool import BaseCLITool
from tools.mixins.migrate_infra_layout import H3Res6MigrationMixin, H3Res6V2MigrationMixin

logger = logging.getLogger(__name__)
_PROF_PQ: Tuple[str, ...] = ("transit_probes_res9_cache.parquet", "valhalla_isochrones_res9.parquet")
_NT_PQ: Tuple[str, ...] = ("edges_res11_cache.parquet", "macro_edges_res9_cache.parquet")
_PROF_TBLS, _WORKAROUNDS = frozenset({"transit_probes_res9_cache", "valhalla_isochrones_res9"}), ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"]


class MigrateInfraLayoutTool(H3Res6V2MigrationMixin, H3Res6MigrationMixin, BaseCLITool):
    """[REG-VAL-11] & [GLOBAL-ARC-27] Lossless migration tool (v1 -> infra_v2, infra_v2 -> infra_v3, monolithic -> h3_res6_v1, h3_res6_v1 -> h3_res6_v2)."""

    def _p(self, key: str) -> Path:
        p = Path(str(self.config[key]).strip().strip('"').strip("'"))
        return p if p.is_absolute() else (self.root_dir / p)
    @staticmethod
    def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True); tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
        try: tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"); os.replace(tmp, path)
        except Exception as exc:
            tmp.unlink(missing_ok=True); logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed atomic JSON write {path}: {exc}")
            raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed atomic JSON write {path}: {exc}") from exc
    @staticmethod
    def _load_json(path: Path) -> Dict[str, Any]:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return doc if isinstance(doc, dict) else {}
    @staticmethod
    def _sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1048576), b""): h.update(chunk)
        return h.hexdigest()
    @classmethod
    def _parquet_files_meta(cls, tb_dir: Path) -> Dict[str, Any]: return {p.name: {"rows": int(pq.read_metadata(p).num_rows), "size_bytes": int(p.stat().st_size), "sha256": cls._sha256_file(p)} for p in sorted(tb_dir.glob("*.parquet"))}
    @staticmethod
    def _swap_active(vt_base: Path, target_hash: str) -> None:
        vt_base.mkdir(parents=True, exist_ok=True); tmp_link = vt_base / f".active.tmp.{os.getpid()}"; tmp_link.unlink(missing_ok=True); os.symlink(target_hash, tmp_link); os.replace(tmp_link, vt_base / "active")
    @staticmethod
    def _move_dir_contents(src: Path, dst: Path) -> int:
        if not src.is_dir(): return 0
        dst.mkdir(parents=True, exist_ok=True); moved = 0
        for item in sorted(src.iterdir()):
            if not (dst / item.name).exists(): shutil.move(item.as_posix(), (dst / item.name).as_posix()); moved += 1
        if src.is_dir() and not any(src.iterdir()): src.rmdir()
        return moved
    def _resolved_cfg(self) -> Dict[str, Any]:
        eff_cfg: Dict[str, Any] = dict(self.config)
        for k in ("global.valhalla_osm_pbf_path", "global.gtfs_sources_cfg_csv", "global.gtfs_route_types_cfg_csv", "global.valhalla_routing_profiles_cfg_csv"): eff_cfg[k] = self._p(k).as_posix()
        for k in ("global.gtfs_profiles_cfg_csv", "global.gtfs_prune_polygons_cfg_csv", "global.gtfs_root_dir"):
            if k in self.config and self._p(k).exists(): eff_cfg[k] = self._p(k).as_posix()
        return eff_cfg
    def _compute_resolved_fingerprint(self) -> Tuple[str, Dict[str, Any]]: return compute_valhalla_graph_fingerprint(self._resolved_cfg())
    def _detect_legacy_fingerprint(self, new_hash: str, vc_base: Path, infra_mp: Path) -> Optional[str]:
        if (self.root_dir / "data/in/valhalla_cache").is_dir():
            for entry in sorted((self.root_dir / "data/in/valhalla_cache").iterdir()):
                if entry.is_dir(): return entry.name
        for cand in (infra_mp, vc_base / new_hash / "cache_manifest.json"):
            doc = self._load_json(cand)
            if isinstance(doc.get("legacy_fingerprint"), str) and doc["legacy_fingerprint"]: return str(doc["legacy_fingerprint"])
        return None
    def _detect_v2_hash(self, tiles_hash: str, vt_base: Path, vc_base: Path, infra_mp: Path, legacy_hash: Optional[str]) -> Optional[str]:
        if legacy_hash and str(legacy_hash).strip(): return str(legacy_hash).strip()
        mdoc = self._load_json(infra_mp)
        if mdoc.get("schema_version") == "infra_v2" and isinstance(mdoc.get("graph_hash"), str) and mdoc["graph_hash"]: return str(mdoc["graph_hash"])
        if isinstance(mdoc.get("legacy_fingerprint"), str) and mdoc["legacy_fingerprint"]: return str(mdoc["legacy_fingerprint"])
        if mdoc.get("schema_version") == "infra_v2" and (vt_base / "active").is_symlink(): return os.readlink(vt_base / "active")
        cands = [d for b in (vt_base, vc_base) if b.is_dir() for d in b.iterdir() if d.is_dir() and not d.is_symlink() and d.name not in (tiles_hash, "active")]
        return "f07f6211c6d2702e" if any(d.name == "f07f6211c6d2702e" for d in cands) else (max(cands, key=lambda d: d.stat().st_mtime).name if cands else None)

    def _run_rollback(self, new_hash: str, legacy_fp: Optional[str]) -> Dict[str, Any]:
        gtfs_rel = str(self.config["global.gtfs_release"]).strip().strip('"').strip("'")
        tb_dir, vt_base, vc_base, infra_mp = self._p("global.transit_baseline_dir") / gtfs_rel, self._p("global.valhalla_tiles_base_dir"), self._p("global.valhalla_cache_dir"), self._p("global.infra_manifest_path")
        mdoc = self._load_json(infra_mp)
        new_hash, legacy_fp, ops = str(mdoc.get("graph_hash") or new_hash), str(mdoc.get("legacy_fingerprint") or legacy_fp or ""), []
        (tb_dir / "transit_baseline_manifest.json").unlink(missing_ok=True); (vt_base / new_hash / "valhalla_tiles_manifest.json").unlink(missing_ok=True)
        if self._move_dir_contents(tb_dir, self.root_dir / "data/in/transit_baseline"): ops.append("rollback:transit_baseline")
        if self._move_dir_contents(vt_base / new_hash, self.root_dir / "data/valhalla_tiles"): ops.append("rollback:valhalla_tiles")
        if (vt_base / "active").is_symlink() or (vt_base / "active").exists(): (vt_base / "active").unlink(); ops.append("unlink:valhalla_tiles/active")
        if legacy_fp and (vc_base / new_hash).is_dir():
            dst_vc = self.root_dir / "data/in/valhalla_cache" / legacy_fp; self._move_dir_contents(vc_base / new_hash, dst_vc)
            if (dst_vc / "cache_manifest.json").is_file():
                cm = self._load_json(dst_vc / "cache_manifest.json"); cm["graph_fingerprint"] = legacy_fp; cm.pop("legacy_fingerprint", None); self._atomic_write_json(dst_vc / "cache_manifest.json", cm)
            ops.append(f"rollback:valhalla_cache->{legacy_fp}")
        if infra_mp.is_file(): infra_mp.unlink(); ops.append("unlink:infra_manifest.json")
        return {"mode": "rollback", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}

    def _run_to_v3(self, tiles_hash: str, fp_man: Dict[str, Any], dry_run: bool, rollback: bool, legacy_hash: Optional[str]) -> Dict[str, Any]:
        prof = resolve_active_gtfs_profile(self._resolved_cfg())
        pid, ref_date, ref_time, stop_win = str(prof["profile_id"]), str(prof["transit_reference_date"]), str(prof["transit_reference_time"]), str(prof["stop_times_window"])
        bh, osm_rel, gtfs_rel = str(fp_man["gtfs_bundle_hash"]), str(self.config["global.osm_release"]).strip().strip('"').strip("'"), str(self.config["global.gtfs_release"]).strip().strip('"').strip("'")
        gp_base, tb_base, vt_base, vc_base, vt_tar_act, infra_mp = self._p("global.gtfs_patched_base_dir"), self._p("global.transit_baseline_dir"), self._p("global.valhalla_tiles_base_dir"), self._p("global.valhalla_cache_dir"), self._p("global.valhalla_tiles_tar_path"), self._p("global.infra_manifest_path")
        v2_h, src_gp, dst_gp, src_tb, dst_tb = self._detect_v2_hash(tiles_hash, vt_base, vc_base, infra_mp, legacy_hash), gp_base / f"{gtfs_rel}_{ref_date}", gp_base / bh, tb_base / gtfs_rel, tb_base / bh
        dst_vt, dst_vc, dst_pvc, now_dt = vt_base / tiles_hash, vc_base / tiles_hash, vc_base / tiles_hash / "profiles" / pid, datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        if rollback:
            if not v2_h: raise ValueError("[REG-VAL-11] [GLOBAL-ARC-27] Cannot rollback infra_v3: missing legacy_fingerprint.")
            ops: List[str] = []; mdoc = self._load_json(infra_mp)
            for s_d, d_d, tag in ((dst_gp, src_gp, "gtfs_patched"), (dst_tb, src_tb, "transit_baseline"), (dst_vt, vt_base / v2_h, "valhalla_tiles")):
                if self._move_dir_contents(s_d, d_d): ops.append(f"rollback_v3:{tag}->{d_d.name}")
            self._swap_active(vt_base, v2_h); ops.append(f"symlink:active->{v2_h}"); v2_vc = vc_base / v2_h; v2_vc.mkdir(parents=True, exist_ok=True)
            cm3, pm3 = self._load_json(dst_vc / "cache_manifest.json"), self._load_json(dst_pvc / "profile_cache_manifest.json")
            for src_d, names in ((dst_vc, _NT_PQ), (dst_pvc, _PROF_PQ)):
                for n in names:
                    if (src_d / n).is_file() and not (v2_vc / n).exists(): shutil.move((src_d / n).as_posix(), (v2_vc / n).as_posix())
            self._atomic_write_json(v2_vc / "cache_manifest.json", {"schema_version": "infra_v2", "graph_fingerprint": v2_h, "updated_at_utc": now_iso, "tables": {**cm3.get("tables", {}), **pm3.get("tables", {})}})
            for rm_p in (dst_pvc / "profile_cache_manifest.json", dst_vc / "cache_manifest.json", infra_mp.parent / "profiles" / f"{pid}.json"): rm_p.unlink(missing_ok=True)
            for rev_f in (sorted((infra_mp.parent / "revisions").glob("REV_MIGRATION_V3_*.json")) if (infra_mp.parent / "revisions").is_dir() else []): rev_f.unlink(missing_ok=True)
            for d_rm in (dst_pvc, dst_vc / "profiles", dst_vc):
                if d_rm.is_dir() and not any(d_rm.iterdir()): d_rm.rmdir()
            self._atomic_write_json(infra_mp, {"schema_version": "infra_v2", "updated_at_utc": now_iso, "producer_run_id": str(mdoc.get("producer_run_id") or "ROLLBACK_V3"), "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "graph_hash": v2_h, "isochrones_coverage_tois": list(mdoc.get("isochrones_coverage_tois", [])), "active_artifacts": {"transit_baseline": src_tb.as_posix(), "valhalla_tiles": (vt_base / v2_h).as_posix(), "valhalla_tiles_active": (vt_base / "active").as_posix(), "valhalla_tiles_tar": vt_tar_act.as_posix(), "valhalla_cache": v2_vc.as_posix(), "gtfs_patched": src_gp.as_posix()}})
            return {"mode": "rollback_v3", "tiles_hash": tiles_hash, "graph_hash": v2_h, "legacy_fingerprint": v2_h, "operations": ops + ["rollback_v3:infra_manifest->infra_v2"]}
        src_vt: Optional[Path] = vt_base / v2_h if v2_h and v2_h != tiles_hash else None
        src_vc: Optional[Path] = vc_base / v2_h if v2_h and v2_h != tiles_hash else None
        ops, plan_moves = [f"symlink:{(vt_base / 'active').as_posix()}->{tiles_hash}", f"manifests_v3:{infra_mp.as_posix()}"], ((src_gp, dst_gp, "move"), (src_tb, dst_tb, "move"), (src_vt, dst_vt, "move"), (src_vc, dst_vc, "split_cache"))
        for ms_d, md_d, mlbl in plan_moves:
            if ms_d is not None and ms_d.is_dir() and ms_d != md_d: ops.append(f"{mlbl}:{ms_d.as_posix()}->{md_d.as_posix()}")
        if dry_run: return {"mode": "dry_run_v3", "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bh, "profile_id": pid, "legacy_fingerprint": v2_h, "operations": ops}
        src_cm = self._load_json(src_vc / "cache_manifest.json") if src_vc is not None else {}
        for ms_d, md_d, _ in plan_moves[:3]:
            if ms_d is not None and ms_d != md_d: self._move_dir_contents(ms_d, md_d)
        for d_mk in (dst_gp, dst_tb, dst_vt, dst_pvc): d_mk.mkdir(parents=True, exist_ok=True)
        self._swap_active(vt_base, tiles_hash)
        if src_vc is not None and src_vc.is_dir():
            for dst_d, pq_names in ((dst_vc, _NT_PQ), (dst_pvc, _PROF_PQ), (dst_vc, ("cache_manifest.json",))):
                for n in pq_names:
                    if (src_vc / n).is_file() and not (dst_d / n).exists(): shutil.move((src_vc / n).as_posix(), (dst_d / n).as_posix())
            if src_vc.is_dir() and not any(src_vc.iterdir()): src_vc.rmdir()
        self._atomic_write_json(dst_gp / "gtfs_patched_manifest.json", {**self._load_json(dst_gp / "gtfs_patched_manifest.json"), "schema_version": "infra_v3", "gtfs_bundle_hash": bh, "profile_id": pid, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "legacy_fingerprint": v2_h, "updated_at_utc": now_iso})
        self._atomic_write_json(dst_tb / "transit_baseline_manifest.json", {**self._load_json(dst_tb / "transit_baseline_manifest.json"), "schema_version": "infra_v3", "gtfs_bundle_hash": bh, "gtfs_release": gtfs_rel, "files": self._parquet_files_meta(dst_tb), "legacy_fingerprint": v2_h, "updated_at_utc": now_iso})
        tar_p, vj_p = dst_vt / "valhalla_tiles.tar", dst_vt / "valhalla.json"
        self._atomic_write_json(dst_vt / "valhalla_tiles_manifest.json", {**self._load_json(dst_vt / "valhalla_tiles_manifest.json"), "schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bh, "stop_times_window": stop_win, "legacy_fingerprint": v2_h, "osm_release": osm_rel, "gtfs_release": gtfs_rel, "valhalla_tiles_tar_size_bytes": int(tar_p.stat().st_size) if tar_p.is_file() else 0, "valhalla_json_sha256": self._sha256_file(vj_p) if vj_p.is_file() else "missing", "workarounds_applied": _WORKAROUNDS})
        dst_cm, pm_prev = self._load_json(dst_vc / "cache_manifest.json"), self._load_json(dst_pvc / "profile_cache_manifest.json")
        all_t = {**src_cm.get("tables", {}), **dst_cm.get("tables", {})}; prof_t = {**{k: v for k, v in all_t.items() if k in _PROF_TBLS}, **pm_prev.get("tables", {})}
        self._atomic_write_json(dst_vc / "cache_manifest.json", {**dst_cm, "schema_version": "infra_v3", "tiles_hash": tiles_hash, "graph_fingerprint": tiles_hash, "gtfs_bundle_hash": bh, "legacy_fingerprint": v2_h, "fingerprint_inputs": fp_man, "updated_at_utc": now_iso, "tables": {k: v for k, v in all_t.items() if k not in _PROF_TBLS}, "profiles": {**dst_cm.get("profiles", {}), pid: {"profile_manifest": f"profiles/{pid}/profile_cache_manifest.json", "updated_at_utc": now_iso}}})
        self._atomic_write_json(dst_pvc / "profile_cache_manifest.json", {**pm_prev, "schema_version": "infra_v3", "profile_id": pid, "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bh, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "legacy_fingerprint": v2_h, "updated_at_utc": now_iso, "tables": prof_t})
        old_im, rev_dir, prof_dir = self._load_json(infra_mp), infra_mp.parent / "revisions", infra_mp.parent / "profiles"
        prev_rev = str(old_im["revision_id"]).strip() if isinstance(old_im.get("revision_id"), str) and str(old_im["revision_id"]).strip() else None
        base_rev, rev_id, seq = f"REV_MIGRATION_V3_{now_dt.strftime('%Y%m%dT%H%M%S')}_{pid}_{tiles_hash}", f"REV_MIGRATION_V3_{now_dt.strftime('%Y%m%dT%H%M%S')}_{pid}_{tiles_hash}", 1
        while (rev_dir / f"{rev_id}.json").exists(): rev_id, seq = f"{base_rev}_{seq}", seq + 1
        iso_toi = prof_t.get("valhalla_isochrones_res9", {}).get("toi")
        tois = sorted({str(t) for t in old_im.get("isochrones_coverage_tois", []) if isinstance(t, str) and t.strip()} | ({str(iso_toi)} if isinstance(iso_toi, str) and iso_toi else set()))
        im_doc = {"schema_version": "infra_v3", "revision_id": rev_id, "previous_revision_id": prev_rev, "active_gtfs_profile": pid, "gtfs_bundle_hash": bh, "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "legacy_fingerprint": v2_h, "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "producer_run_id": str(old_im.get("producer_run_id") or "MIGRATION_V3"), "updated_at_utc": now_iso, "isochrones_coverage_tois": tois, "active_artifacts": {"gtfs_patched": dst_gp.as_posix(), "transit_baseline": dst_tb.as_posix(), "valhalla_tiles": dst_vt.as_posix(), "valhalla_tiles_active": (vt_base / "active").as_posix(), "valhalla_tiles_tar": vt_tar_act.as_posix(), "valhalla_cache": dst_vc.as_posix(), "valhalla_profile_cache": dst_pvc.as_posix()}}
        for out_p in (rev_dir / f"{rev_id}.json", prof_dir / f"{pid}.json", infra_mp): self._atomic_write_json(out_p, im_doc)
        return {"mode": "migrate_v3", "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": bh, "profile_id": pid, "revision_id": rev_id, "legacy_fingerprint": v2_h, "operations": ops}

    def execute(self, dry_run: bool = False, rollback: bool = False, to_v3: bool = False, legacy_hash: Optional[str] = None, to_h3_res6: bool = False, to_h3_res6_v2: bool = False) -> Dict[str, Any]:
        new_hash, fp_man = self._compute_resolved_fingerprint()
        if to_h3_res6_v2: return self.rollback_from_h3_res6_v2(new_hash, fp_man, dry_run=dry_run) if rollback else self.run_to_h3_res6_v2(new_hash, fp_man, dry_run=dry_run)
        if to_h3_res6: return self.rollback_from_h3_res6(new_hash, dry_run=dry_run) if rollback else self.run_to_h3_res6(new_hash, fp_man, dry_run=dry_run)
        if to_v3: return self._run_to_v3(new_hash, fp_man, dry_run=dry_run, rollback=rollback, legacy_hash=legacy_hash)
        osm_rel, gtfs_rel, prof = str(self.config["global.osm_release"]).strip().strip('"').strip("'"), str(self.config["global.gtfs_release"]).strip().strip('"').strip("'"), resolve_active_gtfs_profile(self._resolved_cfg())
        ref_date, ref_time = str(prof["transit_reference_date"]), str(prof["transit_reference_time"])
        tb_dir, vt_base, vt_tar_act, vc_base = self._p("global.transit_baseline_dir") / gtfs_rel, self._p("global.valhalla_tiles_base_dir"), self._p("global.valhalla_tiles_tar_path"), self._p("global.valhalla_cache_dir")
        vt_dir, vc_dir, raw_gtfs, patched_dir, infra_mp = vt_base / new_hash, vc_base / new_hash, (self._p("global.gtfs_root_dir") / gtfs_rel if "global.gtfs_root_dir" in self.config else self._p("global.infra_prepared_dir") / gtfs_rel / "gtfs_normalized"), self._p("global.gtfs_patched_base_dir") / f"{gtfs_rel}_{ref_date}", self._p("global.infra_manifest_path")
        legacy_fp = self._detect_legacy_fingerprint(new_hash, vc_base, infra_mp)
        if rollback: return self._run_rollback(new_hash, legacy_fp)
        l_tb, l_vt, l_vc, l_tmp = self.root_dir / "data/in/transit_baseline", self.root_dir / "data/valhalla_tiles", self.root_dir / "data/in/valhalla_cache", self.root_dir / "data/tmp"
        root_logs = sorted((self.root_dir / "data").glob("*.log")) if (self.root_dir / "data").is_dir() else []
        ops: List[str] = [f"symlink:{(vt_base / 'active').as_posix()}->{new_hash}", f"manifest:{infra_mp.as_posix()}"]
        ops.extend(f"move:{s.as_posix()}->{d.as_posix()}" for s, d in ((l_tb, tb_dir), (l_vt, vt_dir), (l_vc / legacy_fp if legacy_fp else None, vc_dir)) if s and s.is_dir())
        if raw_gtfs.is_dir() and not (patched_dir / "gtfs_patched_manifest.json").is_file(): ops.append(f"copy:{raw_gtfs.as_posix()}->{patched_dir.as_posix()}")
        if l_tmp.exists(): ops.append(f"purge:{l_tmp.as_posix()}")
        ops.extend(f"purge:{lf.as_posix()}" for lf in root_logs)
        if dry_run: return {"mode": "dry_run", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}
        now_utc = datetime.now(timezone.utc).isoformat()
        self._move_dir_contents(l_tb, tb_dir); tb_dir.mkdir(parents=True, exist_ok=True); self._atomic_write_json(tb_dir / "transit_baseline_manifest.json", {"schema_version": "infra_v2", "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "producer_run_id": "MIGRATION_OM91", "created_at_utc": now_utc, "files": self._parquet_files_meta(tb_dir)})
        self._move_dir_contents(l_vt, vt_dir); vt_dir.mkdir(parents=True, exist_ok=True); self._swap_active(vt_base, new_hash)
        tar_p, vj_p = vt_dir / "valhalla_tiles.tar", vt_dir / "valhalla.json"
        self._atomic_write_json(vt_dir / "valhalla_tiles_manifest.json", {"schema_version": "infra_v2", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "valhalla_tiles_tar_size_bytes": int(tar_p.stat().st_size) if tar_p.is_file() else 0, "valhalla_json_sha256": self._sha256_file(vj_p) if vj_p.is_file() else "missing", "workarounds_applied": _WORKAROUNDS})
        if legacy_fp and (l_vc / legacy_fp).is_dir():
            self._move_dir_contents(l_vc / legacy_fp, vc_dir)
            if l_vc.is_dir() and not any(l_vc.iterdir()): l_vc.rmdir()
        vc_dir.mkdir(parents=True, exist_ok=True)
        cm_doc = {**self._load_json(vc_dir / "cache_manifest.json"), "schema_version": "infra_v2", "graph_fingerprint": new_hash, "legacy_fingerprint": legacy_fp, "fingerprint_inputs": fp_man, "updated_at_utc": now_utc}; cm_doc.setdefault("tables", {}); self._atomic_write_json(vc_dir / "cache_manifest.json", cm_doc)
        if raw_gtfs.is_dir() and not (patched_dir / "gtfs_patched_manifest.json").is_file(): shutil.copytree(raw_gtfs, patched_dir, dirs_exist_ok=True)
        patched_dir.mkdir(parents=True, exist_ok=True); self._atomic_write_json(patched_dir / "gtfs_patched_manifest.json", {"schema_version": "infra_v2", "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "producer_run_id": "MIGRATION_OM91", "created_at_utc": now_utc, "source_dir": raw_gtfs.as_posix()})
        iso_toi = cm_doc.get("tables", {}).get("valhalla_isochrones_res9", {}).get("toi")
        self._atomic_write_json(infra_mp, {"schema_version": "infra_v2", "updated_at_utc": now_utc, "producer_run_id": "MIGRATION_OM91", "osm_release": osm_rel, "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "active_artifacts": {"transit_baseline": tb_dir.as_posix(), "valhalla_tiles": vt_dir.as_posix(), "valhalla_tiles_active": (vt_base / "active").as_posix(), "valhalla_tiles_tar": vt_tar_act.as_posix(), "valhalla_cache": vc_dir.as_posix(), "gtfs_patched": patched_dir.as_posix()}, "isochrones_coverage_tois": [iso_toi] if isinstance(iso_toi, str) and iso_toi else []})
        if l_tmp.exists(): shutil.rmtree(l_tmp)
        for lf in root_logs: lf.unlink(missing_ok=True)
        return {"mode": "migrate", "graph_hash": new_hash, "legacy_fingerprint": legacy_fp, "operations": ops}


def main(argv: Optional[List[str]] = None) -> None:
    p = argparse.ArgumentParser(description="[REG-VAL-11] Lossless infra_v2 / infra_v3 / h3_res6_v1 / h3_res6_v2 migration tool.")
    p.add_argument("--to-v3", action="store_true", help="Migrate infra_v2 layout & manifests to infra_v3 governance.")
    p.add_argument("--to-h3-res6", action="store_true", help="Migrate monolithic Valhalla caches to h3_res6_v1 partitions.")
    p.add_argument("--to-h3-res6-v2", action="store_true", help="Migrate h3_res6_v1 Valhalla caches to self-describing h3_res6_v2 in O(1) via os.replace().")
    p.add_argument("--legacy-hash", default=None, help="Explicit infra_v2 graph_hash to migrate or record as legacy_fingerprint.")
    p.add_argument("--dry-run", action="store_true", help="Print planned migration operations without writing.")
    p.add_argument("--rollback", action="store_true", help="Rollback migration to previous layout.")
    a = p.parse_args(argv)
    print(json.dumps(MigrateInfraLayoutTool().execute(dry_run=bool(a.dry_run), rollback=bool(a.rollback), to_v3=bool(a.to_v3), legacy_hash=a.legacy_hash, to_h3_res6=bool(a.to_h3_res6), to_h3_res6_v2=bool(a.to_h3_res6_v2)), indent=2, sort_keys=True))


if __name__ == "__main__": main()
