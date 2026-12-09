# tools/clean_datalake.py

import argparse
from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.utils_dag_routing import list_registered_dags
from core.utils.utils_execution import infra_swap_lock, overture_swap_lock, resolve_infra_swap_lock_path
from core.utils.utils_logging_cli import prune_metrics_registry_to_disk_runs
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool

logger = logging.getLogger(__name__)
_GIB = float(1024 ** 3)
_CFG_PATHS: Tuple[Tuple[str, str], ...] = (
    ("runs_dir", "global.output_base_dir"), ("ov_base", "global.overture_base_dir"), ("ov_manifest", "global.overture_manifest_path"),
    ("inf_manifest", "global.infra_manifest_path"), ("vcache_dir", "global.valhalla_cache_dir"), ("vtiles_dir", "global.valhalla_tiles_base_dir"),
    ("gtfs_dir", "global.gtfs_patched_base_dir"), ("tb_dir", "global.transit_baseline_dir"), ("raw_drops_dir", "global.infra_raw_drops_dir"),
    ("prep_drops_dir", "global.infra_prepared_dir"), ("maps_dir", "global.infra_maps_dir"), ("metrics_dir", "global.metrics_dir"),
)


class CleanDatalakeTool(BaseCLITool):
    """[TOOL-DEVEX-03] [GLOBAL-ARC-27] [GLOBAL-ARC-52] Safe, idempotent Data Lake cleaner under strict V3 whitelist."""

    @staticmethod
    def _parse_tokens(raw: Optional[Union[str, Iterable[str]]], strip_json: bool = False) -> Set[str]:
        if raw is None:
            return set()
        toks = [t.strip() for item in ([raw] if isinstance(raw, str) else list(raw)) for t in str(item).split(",")]
        return {(t[:-5] if strip_json and t.endswith(".json") else t) for t in toks if t}

    @staticmethod
    def _read_json(path: Path) -> Dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Invalid JSON manifest '%s': %s", path.as_posix(), exc)
            raise ValueError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Invalid JSON manifest '{path.as_posix()}': {exc}") from exc
        if not isinstance(payload, dict):
            logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Manifest '%s' must be a JSON object.", path.as_posix())
            raise ValueError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Manifest '{path.as_posix()}' must be a JSON object.")
        return payload

    @staticmethod
    def _path_size_bytes(path: Path) -> int:
        if path.is_symlink():
            return 0
        if path.is_file():
            return int(path.lstat().st_size)
        return sum(int(os.lstat(os.path.join(r, f)).st_size) for r, _, fs in os.walk(path, followlinks=False) for f in fs if os.path.lexists(os.path.join(r, f)))

    @staticmethod
    def _assert_confined(target: Path, data_root: Path) -> None:
        if target.is_symlink() or not target.parent.resolve().is_relative_to(data_root) or not target.resolve().is_relative_to(data_root) or target.resolve() == data_root:
            logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Refusing path outside data_dir confinement: '%s' (data_root='%s').", target.as_posix(), data_root.as_posix())
            raise ValueError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Refusing path outside data_dir confinement: '{target.as_posix()}' (data_root='{data_root.as_posix()}').")

    def _resolve_paths(self, data_dir: Optional[Union[str, Path]]) -> Dict[str, Any]:
        raw_prefix = Path(str(self.config["global.output_base_dir"]).strip().strip('"').strip("'")).parent
        cand = Path(str(data_dir).strip()) if (data_dir is not None and str(data_dir).strip()) else None
        ov_data: Optional[Path] = (cand if cand.is_absolute() else (self.root_dir / cand)) if cand is not None else None
        resolved: Dict[str, Any] = {"active_drop": str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")}
        for alias, cfg_key in _CFG_PATHS:
            val = str(self.config[cfg_key]).strip().strip('"').strip("'")
            if not val:
                logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Empty config path for '%s'.", cfg_key)
                raise ValueError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Empty config path for '{cfg_key}'.")
            rp = Path(val)
            resolved[alias] = (ov_data / rp.relative_to(raw_prefix)) if (ov_data is not None and not rp.is_absolute() and rp.is_relative_to(raw_prefix)) else (rp if rp.is_absolute() else (self.root_dir / rp))
        eff_data: Path = ov_data if ov_data is not None else resolved["runs_dir"].parent
        if not eff_data.is_dir():
            logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Data directory not found: '%s'.", eff_data.as_posix())
            raise FileNotFoundError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Data directory not found: '{eff_data.as_posix()}'.")
        resolved["data_dir"], resolved["data_root"] = eff_data, eff_data.resolve()
        return resolved

    def _collect_whitelist(self, paths: Dict[str, Any], keep_runs: Set[str], keep_infra_revs: Set[str], strict_active_only: bool = False) -> Dict[str, Set[str]]:
        rev_keys: Tuple[str, ...] = ("revision_id",) if strict_active_only else ("revision_id", "previous_revision_id")
        ov_doc = self._read_json(paths["ov_manifest"])
        keep_ov_rel: Set[str] = ({str(ov_doc.get("active_release") or "").strip()} - {""}) | ({(paths["ov_base"] / "active").resolve().name} if (paths["ov_base"] / "active").is_symlink() else set())
        keep_ov_revs: Set[str] = {str(ov_doc.get(k) or "").strip() for k in rev_keys} - {""}
        inf_doc, inf_mroot = self._read_json(paths["inf_manifest"]), paths["inf_manifest"].parent
        prof_docs = [self._read_json(p) for p in sorted((inf_mroot / "profiles").glob("*.json"))] if (inf_mroot / "profiles").is_dir() else []
        eff_inf_revs: Set[str] = set(keep_infra_revs) | {str(d.get(k) or "").strip() for d in (inf_doc, *prof_docs) for k in rev_keys} - {""}
        rev_docs = [self._read_json(inf_mroot / "revisions" / f"{r}.json") for r in sorted(eff_inf_revs)]
        keep_tiles: Set[str] = {(paths["vtiles_dir"] / "active").resolve().name} if (paths["vtiles_dir"] / "active").is_symlink() else set()
        keep_gtfs: Set[str] = set()
        keep_cache: Set[str] = set()
        for doc in (d for d in (inf_doc, *prof_docs, *rev_docs) if d):
            raw_arts = doc.get("active_artifacts")
            arts: Dict[str, Any] = raw_arts if isinstance(raw_arts, dict) else {}
            keep_tiles.update(({str(doc.get(k) or "").strip() for k in ("tiles_hash", "graph_hash")} - {""}) | {Path(str(arts[k]).strip()).name for k in ("valhalla_tiles",) if str(arts.get(k) or "").strip()})
            keep_gtfs.update(({str(doc.get("gtfs_bundle_hash") or "").strip()} - {""}) | {Path(str(arts[k]).strip()).name for k in ("gtfs_patched", "transit_baseline") if str(arts.get(k) or "").strip()})
            osm_b, osm_h, v3_a = str(doc.get("osm_bundle_id") or "").strip(), str(doc.get("osm_graph_hash") or "").strip(), str(arts.get("valhalla_v3_cache") or "").strip()
            if str(doc.get("v3_cache_layout") or "").strip() == "h3_res6_v3" or str(doc.get("cache_layout") or "").strip() == "h3_res6_v3" or v3_a or osm_h:
                keep_cache.update(({Path(v3_a).name} if v3_a else set()) | ({f"{osm_b}__{osm_h}"} if osm_b and osm_h else set()))
            else:
                v2_a, th = str(arts.get("valhalla_cache") or "").strip(), str(doc.get("tiles_hash") or doc.get("graph_hash") or "").strip()
                keep_cache.update(({Path(v2_a).name} if v2_a else set()) | ({f"{osm_b}__{th}"} if osm_b and th else set()))
        keep_drops: Set[str] = ({paths["active_drop"]} - {""}) | ({(paths["prep_drops_dir"] / "active").resolve().name} if (paths["prep_drops_dir"] / "active").is_symlink() else set())
        eff_runs: Set[str] = set(keep_runs) | ({str(inf_doc.get("producer_run_id") or "").strip()} - {""})
        return {
            "overture_releases": keep_ov_rel, "overture_revisions": keep_ov_revs, "infra_revisions": eff_inf_revs,
            "infra_valhalla_cache": keep_cache, "infra_valhalla_tiles": keep_tiles, "infra_gtfs": keep_gtfs,
            "drops": keep_drops, "runs": eff_runs, "static_protected": {paths["maps_dir"].as_posix(), paths["metrics_dir"].as_posix()},
        }

    def _scan_candidates(self, paths: Dict[str, Any], wl: Dict[str, Set[str]], include_archives: bool, purge_old_drops: bool) -> List[Tuple[str, Path]]:
        found: List[Tuple[str, Path]] = []
        ov_base, ov_mroot, inf_mroot, dags = paths["ov_base"], paths["ov_manifest"].parent, paths["inf_manifest"].parent, list_registered_dags(self.config)
        dir_specs: List[Tuple[str, Path, Set[str]]] = [
            ("overture_releases", ov_base, {"manifests", "active"} | wl["overture_releases"]),
            ("infra_valhalla_cache", paths["vcache_dir"], wl["infra_valhalla_cache"]),
            ("infra_valhalla_tiles", paths["vtiles_dir"], {"active"} | wl["infra_valhalla_tiles"]),
            ("infra_gtfs_and_baseline", paths["gtfs_dir"], wl["infra_gtfs"]),
            ("infra_gtfs_and_baseline", paths["tb_dir"], wl["infra_gtfs"]),
            *(("old_drops", d, ex) for d, ex in (((paths["raw_drops_dir"], wl["drops"]), (paths["prep_drops_dir"], {"active"} | wl["drops"])) if purge_old_drops else ())),
            *(("runs_active", paths["runs_dir"] / dag, {"_archive"} | wl["runs"]) for dag in dags),
        ]
        for cat, root, excl in dir_specs:
            if root.is_dir():
                found.extend((cat, p) for p in sorted(root.iterdir()) if p.is_dir() and not p.is_symlink() and not p.name.startswith(".") and p.name not in excl)
        for cat, fdir, pat, keep in (("overture_manifests", ov_mroot / "releases", "*.json", wl["overture_releases"]), ("overture_manifests", ov_mroot / "revisions", "OVERTURE_REV_*.json", wl["overture_revisions"]), ("infra_revisions", inf_mroot / "revisions", "REV_*.json", wl["infra_revisions"])):
            if fdir.is_dir():
                found.extend((cat, p) for p in sorted(fdir.glob(pat)) if not p.is_symlink() and p.stem not in keep)
        if (ov_base / ".staging").is_dir():
            found.extend(("overture_manifests", p) for p in sorted((ov_base / ".staging").iterdir()) if not p.is_symlink())
        if paths["runs_dir"].is_dir():
            found.extend(("runs_strays", p) for p in sorted(paths["runs_dir"].iterdir()) if p.is_dir() and not p.is_symlink() and p.name.startswith("run_"))
        if include_archives:
            for adir, excl in [((paths["runs_dir"] / d / "_archive"), wl["runs"]) for d in dags] + [(paths["data_dir"] / "batches" / "_archive", set())]:
                if adir.is_dir():
                    found.extend(("archives", p) for p in sorted(adir.iterdir()) if not p.is_symlink() and p.name not in excl)
        for _cat, cand in found:
            self._assert_confined(cand, paths["data_root"])
        return found

    def execute(
        self, apply: bool = False, keep_runs: Optional[Union[str, Iterable[str]]] = None,
        keep_infra_revs: Optional[Union[str, Iterable[str]]] = None, include_archives: bool = False,
        purge_old_drops: bool = False, data_dir: Optional[Union[str, Path]] = None,
        strict_active_only: bool = False, prune_metrics: bool = False,
    ) -> Dict[str, Any]:
        paths = self._resolve_paths(data_dir)
        kr, kir = self._parse_tokens(keep_runs), self._parse_tokens(keep_infra_revs, strip_json=True)
        deleted: List[Dict[str, Any]] = []
        with ExitStack() as stack:
            if apply:
                raw_il = resolve_infra_swap_lock_path(self.config)
                ov_lk: Union[Dict[str, Any], Path] = (paths["ov_base"] / ".overture_swap.lock") if (data_dir is not None or self.root_dir != Path(".")) else self.config
                inf_lk = (paths["vtiles_dir"].parent / ".infra_swap.lock") if data_dir is not None else (raw_il if raw_il.is_absolute() else (self.root_dir / raw_il))
                stack.enter_context(overture_swap_lock(ov_lk, exclusive=True))
                stack.enter_context(infra_swap_lock(inf_lk, exclusive=True))
            wl = self._collect_whitelist(paths, kr, kir, strict_active_only=strict_active_only)
            raw_cands = self._scan_candidates(paths, wl, include_archives, purge_old_drops)
            candidates: List[Dict[str, Any]] = [{"category": cat, "path": p.as_posix(), "bytes": self._path_size_bytes(p)} for cat, p in raw_cands]
            if apply:
                for item, (_cat, p) in zip(candidates, raw_cands):
                    self._assert_confined(p, paths["data_root"])
                    try:
                        shutil.rmtree(p) if p.is_dir() else p.unlink()
                    except OSError as exc:
                        logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Failed deleting '%s': %s", p.as_posix(), exc)
                        raise RuntimeError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Failed deleting '{p.as_posix()}': {exc}") from exc
                    deleted.append(item)
        metrics_pruned: Optional[Dict[str, Any]] = prune_metrics_registry_to_disk_runs(paths["metrics_dir"], paths["runs_dir"], config=self.config, dry_run=(not apply)) if prune_metrics else None
        by_cat: Dict[str, Dict[str, Any]] = {}
        for item in candidates:
            ent = by_cat.setdefault(str(item["category"]), {"count": 0, "deleted": 0, "bytes": 0, "gib": 0.0})
            ent["count"], ent["bytes"] = ent["count"] + 1, ent["bytes"] + int(item["bytes"])
        for item in deleted:
            by_cat[str(item["category"])]["deleted"] += 1
        for ent in by_cat.values():
            ent["gib"] = round(ent["bytes"] / _GIB, 4)
        reclaim_b, freed_b = sum(int(c["bytes"]) for c in candidates), sum(int(d["bytes"]) for d in deleted)
        return {"mode": "apply" if apply else "dry_run", "strict_active_only": strict_active_only, "data_dir": paths["data_dir"].as_posix(), "protected": {k: sorted(v) for k, v in wl.items()}, "candidates_count": len(candidates), "deleted_count": len(deleted), "reclaimable_bytes": reclaim_b, "freed_bytes": freed_b, "reclaimable_gib": round(reclaim_b / _GIB, 4), "freed_gib": round(freed_b / _GIB, 4), "by_category": by_cat, "candidates": candidates, "deleted": deleted, "metrics_pruned": metrics_pruned}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-03] Preview or purge obsolete Data Lake artifacts under V3 whitelist.")
    for fl, hlp in (("--dry-run", "Preview without mutation (default)"), ("--apply", "Execute purge under exclusive locks"), ("--include-archives", "Also purge _archive/ folders"), ("--purge-old-drops", "Also purge non-active drops"), ("--strict-active-only", "Exclude previous_revision_id from whitelist"), ("--prune-metrics", "Prune data/metrics/ Parquets to surviving disk runs")):
        parser.add_argument(fl, action="store_true", help=hlp)
    parser.add_argument("--keep-runs", action="append", default=[], help="Comma-separated or repeated run IDs to protect")
    parser.add_argument("--keep-infra-revs", action="append", default=[], help="Comma-separated or repeated INFRA revision IDs to protect")
    parser.add_argument("--data-dir", default=None, help="Explicit data directory override")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON report")
    args = parser.parse_args(argv)
    rep = CleanDatalakeTool().execute(apply=bool(args.apply and not args.dry_run), keep_runs=args.keep_runs, keep_infra_revs=args.keep_infra_revs, include_archives=args.include_archives, purge_old_drops=args.purge_old_drops, data_dir=args.data_dir, strict_active_only=args.strict_active_only, prune_metrics=args.prune_metrics)
    if args.as_json:
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        print(f"=== [TOOL-DEVEX-03] DATALAKE CLEAN ({rep['mode'].upper()}) ===\nData dir   : {rep['data_dir']}\nCandidates : {rep['candidates_count']} ({rep['reclaimable_gib']:.4f} GiB) | Deleted: {rep['deleted_count']} ({rep['freed_gib']:.4f} GiB)")
        rows: List[Tuple[str, ...]] = [(str(c), str(d["count"]), str(d["deleted"]), f"{d['gib']:.4f}") for c, d in sorted(rep["by_category"].items())]
        if rows:
            print(format_ascii_table(("Category", "Candidates", "Deleted", "Size (GiB)"), rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
