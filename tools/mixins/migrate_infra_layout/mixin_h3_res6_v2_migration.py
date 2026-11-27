# tools/mixins/migrate_infra_layout/mixin_h3_res6_v2_migration.py

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Tuple

from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import infra_swap_lock, valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_manifest_refs import (
    format_h3_res6_partition_filename,
    resolve_valhalla_cache_dir_names,
)

logger = logging.getLogger(__name__)
_V1_PART_RE = re.compile(r"^h3_res6=([0-9a-f]{15})\.parquet$")
_V2_HASH_SUFFIX_RE = re.compile(r"__[0-9a-f]{8,}$")
_SHARED_KIND_MAP = (("edges_res11_cache", "edges_res11"), ("macro_edges_res9_cache", "macro_edges_res9"))
_PROFILE_KIND_MAP = (("transit_probes_res9_cache", "transit_probes_res9"), ("valhalla_isochrones_res9", "isochrones_res9"))
_ROLLBACK_JOURNAL = "migration_h3_res6_v2_rollback.json"


class H3Res6V2MigrationMixin:
    """[REG-VAL-11] & [GLOBAL-ARC-50] O(1) os.replace() h3_res6_v1 -> h3_res6_v2 Valhalla cache migration & rollback mixin."""

    def _resolve_v2_migration_context(self: Any, tiles_hash: str, fp_man: Dict[str, Any]) -> Dict[str, Any]:
        active_profile = resolve_active_gtfs_profile(self._resolved_cfg())
        infra_mp = self._p("global.infra_manifest_path")
        old_im = self._load_json(infra_mp)
        im_bnd = str(old_im.get("osm_bundle_id") or "").strip()
        osm_bundle_id = im_bnd if (im_bnd and old_im.get("tiles_hash") == tiles_hash) else str(active_profile["osm_bundle_id"])
        vc_base = self._p("global.valhalla_cache_dir")
        raw_vc_base = Path(str(self.config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
        v1_dir = vc_base / tiles_hash
        v2_dir_name = f"{osm_bundle_id}__{tiles_hash}"
        v2_dir = vc_base / v2_dir_name
        swap_lock_p = self._p("global.valhalla_tiles_base_dir").parent / ".infra_swap.lock"
        return {
            "active_profile": active_profile,
            "infra_mp": infra_mp,
            "old_im": old_im,
            "osm_bundle_id": osm_bundle_id,
            "gtfs_bundle_hash": str(fp_man["gtfs_bundle_hash"]),
            "vc_base": vc_base,
            "raw_vc_base": raw_vc_base,
            "v1_dir": v1_dir,
            "v2_dir_name": v2_dir_name,
            "v2_dir": v2_dir,
            "swap_lock_p": swap_lock_p,
        }

    def _scan_v1_to_v2_plan(
        self: Any, src_root: Path, osm_bundle_id: str, tiles_hash: str, default_gtfs_hash: str,
    ) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Dict[str, Any]]]:
        file_renames: List[Dict[str, str]] = []
        profile_renames: List[Dict[str, str]] = []
        profile_manifests_orig: Dict[str, Dict[str, Any]] = {}
        for tdir_name, table_kind in _SHARED_KIND_MAP:
            tdir = src_root / tdir_name
            if tdir.is_dir():
                for f in sorted(tdir.iterdir()):
                    m = _V1_PART_RE.match(f.name) if f.is_file() else None
                    if m:
                        v2_fn = format_h3_res6_partition_filename(m.group(1), table_kind, tiles_hash)
                        file_renames.append({"rel_dir": tdir_name, "v1_name": f.name, "v2_name": v2_fn})
        prof_root = src_root / "profiles"
        if prof_root.is_dir():
            for pd in sorted(d for d in prof_root.iterdir() if d.is_dir()):
                pm_doc = self._load_json(pd / "profile_cache_manifest.json")
                pid = str(pm_doc.get("profile_id") or _V2_HASH_SUFFIX_RE.sub("", pd.name)).strip()
                prof_gtfs_hash = str(pm_doc.get("gtfs_bundle_hash") or default_gtfs_hash).strip()
                _, v2_pname = resolve_valhalla_cache_dir_names(osm_bundle_id, tiles_hash, pid, prof_gtfs_hash)
                if pm_doc:
                    profile_manifests_orig[pd.name] = pm_doc
                for tdir_name, table_kind in _PROFILE_KIND_MAP:
                    tdir = pd / tdir_name
                    if tdir.is_dir():
                        for f in sorted(tdir.iterdir()):
                            m = _V1_PART_RE.match(f.name) if f.is_file() else None
                            if m:
                                v2_fn = format_h3_res6_partition_filename(m.group(1), table_kind, prof_gtfs_hash)
                                file_renames.append({"rel_dir": f"profiles/{pd.name}/{tdir_name}", "v1_name": f.name, "v2_name": v2_fn})
                if pd.name != v2_pname:
                    profile_renames.append({"v1_name": pd.name, "v2_name": v2_pname, "profile_id": pid, "gtfs_bundle_hash": prof_gtfs_hash})
        return file_renames, profile_renames, profile_manifests_orig

    def run_to_h3_res6_v2(self: Any, tiles_hash: str, fp_man: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        ctx = self._resolve_v2_migration_context(tiles_hash, fp_man)
        osm_bnd, bh, infra_mp, old_im = ctx["osm_bundle_id"], ctx["gtfs_bundle_hash"], ctx["infra_mp"], ctx["old_im"]
        v1_dir, v2_dir, v2_name, raw_vc = ctx["v1_dir"], ctx["v2_dir"], ctx["v2_dir_name"], ctx["raw_vc_base"]
        with infra_swap_lock(ctx["swap_lock_p"], exclusive=True):
            if not v1_dir.is_dir() and not v2_dir.is_dir():
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Missing Valhalla cache directory for tiles_hash={tiles_hash}: neither {v1_dir} nor {v2_dir} exists.")
                raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-27] Missing Valhalla cache directory for tiles_hash={tiles_hash}: neither {v1_dir} nor {v2_dir} exists.")
            src_root = v1_dir if v1_dir.is_dir() else v2_dir
            with valhalla_cache_write_lock(src_root):
                file_renames, prof_renames, pm_orig = self._scan_v1_to_v2_plan(src_root, osm_bnd, tiles_hash, bh)
                cm_doc = self._load_json(src_root / "cache_manifest.json")
                if v2_dir.is_dir() and not v1_dir.exists() and not file_renames and not prof_renames and cm_doc.get("cache_layout") == "h3_res6_v2":
                    return {"mode": "migrate_h3_res6_v2", "tiles_hash": tiles_hash, "osm_bundle_id": osm_bnd, "already_migrated": True, "v2_dir": v2_dir.as_posix(), "operations": []}
                ops: List[str] = [f"rename_file:{r['rel_dir']}/{r['v1_name']}->{r['v2_name']}" for r in file_renames]
                ops.extend(f"rename_profile:{r['v1_name']}->{r['v2_name']}" for r in prof_renames)
                if src_root == v1_dir and v1_dir != v2_dir:
                    ops.append(f"rename_dir:{v1_dir.name}->{v2_name}")
                if dry_run:
                    return {"mode": "dry_run_h3_res6_v2", "tiles_hash": tiles_hash, "osm_bundle_id": osm_bnd, "v1_dir": v1_dir.as_posix(), "v2_dir": v2_dir.as_posix(), "already_migrated": False, "file_renames_count": len(file_renames), "profile_renames_count": len(prof_renames), "operations": ops}
                infra_profs_bk: Dict[str, Dict[str, Any]] = {}
                prof_man_dir = infra_mp.parent / "profiles"
                if prof_man_dir.is_dir():
                    for pf in sorted(prof_man_dir.glob("*.json")):
                        pdoc = self._load_json(pf)
                        if pdoc.get("tiles_hash") == tiles_hash or pdoc.get("graph_hash") == tiles_hash:
                            infra_profs_bk[pf.name] = pdoc
                for r in file_renames:
                    os.replace(src_root / r["rel_dir"] / r["v1_name"], src_root / r["rel_dir"] / r["v2_name"])
                for r in prof_renames:
                    os.replace(src_root / "profiles" / r["v1_name"], src_root / "profiles" / r["v2_name"])
                if src_root == v1_dir and v1_dir != v2_dir:
                    os.replace(v1_dir, v2_dir)
                now_dt = datetime.now(timezone.utc)
                now_iso = now_dt.isoformat()
                active_pid = str(old_im.get("active_gtfs_profile") or ctx["active_profile"]["profile_id"]).strip()
                prev_rev = str(old_im["revision_id"]).strip() if isinstance(old_im.get("revision_id"), str) and old_im["revision_id"].strip() else None
                rev_dir = infra_mp.parent / "revisions"
                base_rev = f"REV_MIGRATION_H3_RES6_V2_{now_dt.strftime('%Y%m%dT%H%M%S')}_{active_pid}_{tiles_hash}"
                rev_id, seq = base_rev, 1
                while (rev_dir / f"{rev_id}.json").exists():
                    rev_id, seq = f"{base_rev}_{seq}", seq + 1
                journal = {"schema_version": "h3_res6_v2_rollback_v1", "tiles_hash": tiles_hash, "osm_bundle_id": osm_bnd, "gtfs_bundle_hash": bh, "v1_dir_name": v1_dir.name, "v2_dir_name": v2_name, "revision_id": rev_id, "profile_dir_renames": prof_renames, "file_renames": file_renames, "manifests_backup": {"cache_manifest": cm_doc, "profile_manifests": pm_orig, "infra_manifest": old_im, "infra_profiles": infra_profs_bk}}
                self._atomic_write_json(v2_dir / _ROLLBACK_JOURNAL, journal)
                cm_profs: Dict[str, Any] = dict(cm_doc["profiles"]) if isinstance(cm_doc.get("profiles"), dict) else {}
                pid_to_v2_name: Dict[str, str] = {}
                if (v2_dir / "profiles").is_dir():
                    for pd in sorted(d for d in (v2_dir / "profiles").iterdir() if d.is_dir()):
                        pm_p = pd / "profile_cache_manifest.json"
                        pm_cur = self._load_json(pm_p)
                        pid = str(pm_cur.get("profile_id") or _V2_HASH_SUFFIX_RE.sub("", pd.name)).strip()
                        pid_to_v2_name[pid] = pd.name
                        if pm_p.is_file():
                            self._atomic_write_json(pm_p, {**pm_cur, "cache_layout": "h3_res6_v2", "osm_bundle_id": osm_bnd, "updated_at_utc": now_iso})
                        cm_profs[pid] = {"profile_manifest": f"profiles/{pd.name}/profile_cache_manifest.json", "updated_at_utc": now_iso}
                self._atomic_write_json(v2_dir / "cache_manifest.json", {**cm_doc, "cache_layout": "h3_res6_v2", "osm_bundle_id": osm_bnd, "updated_at_utc": now_iso, "profiles": cm_profs})
                for fname, pdoc in infra_profs_bk.items():
                    ppid = str(pdoc.get("active_gtfs_profile") or Path(fname).stem).strip()
                    p_v2 = pid_to_v2_name.get(ppid) or f"{ppid}__{str(pdoc.get('gtfs_bundle_hash') or bh)}"
                    arts = dict(pdoc["active_artifacts"]) if isinstance(pdoc.get("active_artifacts"), dict) else {}
                    arts["valhalla_cache"], arts["valhalla_profile_cache"] = (raw_vc / v2_name).as_posix(), (raw_vc / v2_name / "profiles" / p_v2).as_posix()
                    self._atomic_write_json(prof_man_dir / fname, {**pdoc, "cache_layout": "h3_res6_v2", "osm_bundle_id": osm_bnd, "active_artifacts": arts, "updated_at_utc": now_iso})
                act_p_v2 = pid_to_v2_name.get(active_pid) or f"{active_pid}__{bh}"
                im_arts = dict(old_im["active_artifacts"]) if isinstance(old_im.get("active_artifacts"), dict) else {}
                im_arts["valhalla_cache"], im_arts["valhalla_profile_cache"] = (raw_vc / v2_name).as_posix(), (raw_vc / v2_name / "profiles" / act_p_v2).as_posix()
                im_doc = {**old_im, "schema_version": "infra_v3", "cache_layout": "h3_res6_v2", "osm_bundle_id": osm_bnd, "revision_id": rev_id, "previous_revision_id": prev_rev, "active_artifacts": im_arts, "updated_at_utc": now_iso}
                self._atomic_write_json(rev_dir / f"{rev_id}.json", im_doc)
                self._atomic_write_json(infra_mp, im_doc)
                return {"mode": "migrate_h3_res6_v2", "tiles_hash": tiles_hash, "osm_bundle_id": osm_bnd, "already_migrated": False, "revision_id": rev_id, "v2_dir": v2_dir.as_posix(), "file_renames_count": len(file_renames), "profile_renames_count": len(prof_renames), "operations": ops}

    def rollback_from_h3_res6_v2(self: Any, tiles_hash: str, fp_man: Dict[str, Any], dry_run: bool = False) -> Dict[str, Any]:
        ctx = self._resolve_v2_migration_context(tiles_hash, fp_man)
        v1_dir, v2_dir, infra_mp = ctx["v1_dir"], ctx["v2_dir"], ctx["infra_mp"]
        journal_p = v2_dir / _ROLLBACK_JOURNAL
        with infra_swap_lock(ctx["swap_lock_p"], exclusive=True):
            if not v2_dir.is_dir() or not journal_p.is_file():
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Cannot rollback h3_res6_v2: missing rollback journal {journal_p}")
                raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-27] Cannot rollback h3_res6_v2: missing rollback journal {journal_p}")
            with valhalla_cache_write_lock(v2_dir):
                journal = self._load_json(journal_p)
                prof_renames: List[Dict[str, str]] = list(journal.get("profile_dir_renames") or [])
                file_renames: List[Dict[str, str]] = list(journal.get("file_renames") or [])
                rev_id = str(journal.get("revision_id") or "")
                ops: List[str] = [f"restore_dir:{v2_dir.name}->{v1_dir.name}"] if v2_dir != v1_dir else []
                ops.extend(f"restore_profile:{r['v2_name']}->{r['v1_name']}" for r in prof_renames)
                ops.extend(f"restore_file:{r['rel_dir']}/{r['v2_name']}->{r['v1_name']}" for r in file_renames)
                if dry_run:
                    return {"mode": "dry_run_rollback_h3_res6_v2", "tiles_hash": tiles_hash, "v1_dir": v1_dir.as_posix(), "v2_dir": v2_dir.as_posix(), "operations": ops}
                if v2_dir != v1_dir and v2_dir.is_dir():
                    os.replace(v2_dir, v1_dir)
                for r in prof_renames:
                    os.replace(v1_dir / "profiles" / r["v2_name"], v1_dir / "profiles" / r["v1_name"])
                for r in file_renames:
                    os.replace(v1_dir / r["rel_dir"] / r["v2_name"], v1_dir / r["rel_dir"] / r["v1_name"])
                bk: Dict[str, Any] = journal.get("manifests_backup") if isinstance(journal.get("manifests_backup"), dict) else {}
                if isinstance(bk.get("cache_manifest"), dict) and bk["cache_manifest"]:
                    self._atomic_write_json(v1_dir / "cache_manifest.json", bk["cache_manifest"])
                if isinstance(bk.get("profile_manifests"), dict):
                    for pname, pdoc in bk["profile_manifests"].items():
                        if isinstance(pdoc, dict) and pdoc:
                            self._atomic_write_json(v1_dir / "profiles" / pname / "profile_cache_manifest.json", pdoc)
                if isinstance(bk.get("infra_profiles"), dict):
                    for fname, pdoc in bk["infra_profiles"].items():
                        if isinstance(pdoc, dict) and pdoc:
                            self._atomic_write_json(infra_mp.parent / "profiles" / fname, pdoc)
                if isinstance(bk.get("infra_manifest"), dict) and bk["infra_manifest"]:
                    self._atomic_write_json(infra_mp, bk["infra_manifest"])
                if rev_id:
                    (infra_mp.parent / "revisions" / f"{rev_id}.json").unlink(missing_ok=True)
                (v1_dir / _ROLLBACK_JOURNAL).unlink(missing_ok=True)
                return {"mode": "rollback_h3_res6_v2", "tiles_hash": tiles_hash, "v1_dir": v1_dir.as_posix(), "revision_removed": rev_id, "operations": ops}
