# tools/clean_datalake.py

import argparse
from contextlib import ExitStack
import json
import logging
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.utils_execution import infra_swap_lock, overture_swap_lock, resolve_infra_swap_lock_path
from core.utils.utils_logging_cli import prune_metrics_registry_to_disk_runs
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.manage_pins import ManagePinsTool
from tools.mixins.clean_datalake import CleanScannerMixin, CleanWhitelistMixin

logger = logging.getLogger(__name__)
_GIB = float(1024 ** 3)


class CleanDatalakeTool(CleanWhitelistMixin, CleanScannerMixin, BaseCLITool):
    """[TOOL-DEVEX-03] [TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-52] Safe, idempotent Data Lake cleaner under strict V3 whitelist and pin cascade."""

    def execute(
        self,
        apply: bool = False,
        keep_runs: Optional[Union[str, Iterable[str]]] = None,
        keep_infra_revs: Optional[Union[str, Iterable[str]]] = None,
        include_archives: bool = False,
        purge_old_drops: bool = False,
        data_dir: Optional[Union[str, Path]] = None,
        strict_active_only: bool = False,
        prune_metrics: bool = False,
        keep_betas: Optional[Union[str, Iterable[str]]] = None,
    ) -> Dict[str, Any]:
        paths = self._resolve_paths(data_dir)
        kr, kir, kb = self._parse_tokens(keep_runs), self._parse_tokens(keep_infra_revs, strip_json=True), self._parse_tokens(keep_betas)
        deleted: List[Dict[str, Any]] = []
        pins_index_refreshed = False
        with ExitStack() as stack:
            if apply:
                raw_il = resolve_infra_swap_lock_path(self.config)
                ov_lk: Union[Dict[str, Any], Path] = (paths["ov_base"] / ".overture_swap.lock") if (data_dir is not None or self.root_dir != Path(".")) else self.config
                inf_lk = (paths["vtiles_dir"].parent / ".infra_swap.lock") if data_dir is not None else (raw_il if raw_il.is_absolute() else (self.root_dir / raw_il))
                stack.enter_context(overture_swap_lock(ov_lk, exclusive=True))
                stack.enter_context(infra_swap_lock(inf_lk, exclusive=True))
            wl, pinned_protected, broken_pins, beta_purgeable = self._collect_whitelist(
                paths, kr, kir, strict_active_only=strict_active_only, keep_betas=kb,
            )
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
                purged_betas = [Path(str(d["path"])).name for d in deleted if d["category"] == "beta_pins"]
                if purged_betas:
                    ManagePinsTool(root_dir=self.root_dir, config=self.config).rebuild_pins_index(
                        paths["data_dir"],
                        event={
                            "action": "purge", "scope": "beta", "target_id": ",".join(purged_betas),
                            "status": "PURGED", "build_id": "-", "git_commit": "-",
                            "details": f"datalake-clean purged {len(purged_betas)} beta pin(s)",
                        },
                    )
                    pins_index_refreshed = True
        metrics_pruned: Optional[Dict[str, Any]] = prune_metrics_registry_to_disk_runs(paths["metrics_dir"], paths["runs_dir"], config=self.config, dry_run=(not apply)) if prune_metrics else None
        by_cat: Dict[str, Dict[str, Any]] = {}
        for item in candidates:
            ent = by_cat.setdefault(str(item["category"]), {"count": 0, "deleted": 0, "bytes": 0, "gib": 0.0})
            ent["count"], ent["bytes"] = ent["count"] + 1, ent["bytes"] + int(item["bytes"])
            ent["gib"] = round(ent["bytes"] / _GIB, 4)
        for item in deleted:
            by_cat[str(item["category"])]["deleted"] += 1
        reclaim_b, freed_b = sum(int(c["bytes"]) for c in candidates), sum(int(d["bytes"]) for d in deleted)
        return {
            "mode": "apply" if apply else "dry_run", "strict_active_only": strict_active_only,
            "data_dir": paths["data_dir"].as_posix(), "protected": {k: sorted(v) for k, v in wl.items()},
            "pinned_protected": pinned_protected, "broken_pins": broken_pins, "beta_purgeable": beta_purgeable,
            "beta_pins_count": int(by_cat["beta_pins"]["count"]) if "beta_pins" in by_cat else 0,
            "infra_valhalla_profile_cache_count": int(by_cat["infra_valhalla_profile_cache"]["count"]) if "infra_valhalla_profile_cache" in by_cat else 0,
            "pins_index_refreshed": pins_index_refreshed,
            "candidates_count": len(candidates), "deleted_count": len(deleted),
            "reclaimable_bytes": reclaim_b, "freed_bytes": freed_b,
            "reclaimable_gib": round(reclaim_b / _GIB, 4), "freed_gib": round(freed_b / _GIB, 4),
            "by_category": by_cat, "candidates": candidates, "deleted": deleted, "metrics_pruned": metrics_pruned,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-03] Preview or purge obsolete Data Lake artifacts under V3 whitelist.")
    for fl, hlp in (
        ("--dry-run", "Preview without mutation (default)"), ("--apply", "Execute purge under exclusive locks"),
        ("--include-archives", "Also purge _archive/ folders"), ("--purge-old-drops", "Also purge non-active drops"),
        ("--strict-active-only", "Exclude previous_revision_id from whitelist"),
        ("--prune-metrics", "Prune data/metrics/ Parquets to surviving disk runs"),
    ):
        parser.add_argument(fl, action="store_true", help=hlp)
    for fl, hlp in (
        ("--keep-runs", "Comma-separated or repeated run IDs to protect"),
        ("--keep-infra-revs", "Comma-separated or repeated INFRA revision IDs to protect"),
        ("--keep-betas", "Comma-separated or repeated BETA release IDs to protect"),
    ):
        parser.add_argument(fl, action="append", default=[], help=hlp)
    parser.add_argument("--data-dir", default=None, help="Explicit data directory override")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON report")
    args = parser.parse_args(argv)
    rep = CleanDatalakeTool().execute(
        apply=bool(args.apply and not args.dry_run), keep_runs=args.keep_runs, keep_infra_revs=args.keep_infra_revs,
        include_archives=args.include_archives, purge_old_drops=args.purge_old_drops, data_dir=args.data_dir,
        strict_active_only=args.strict_active_only, prune_metrics=args.prune_metrics, keep_betas=args.keep_betas,
    )
    if args.as_json:
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        bp_del = int(rep["by_category"]["beta_pins"]["deleted"]) if "beta_pins" in rep["by_category"] else 0
        pc_del = int(rep["by_category"]["infra_valhalla_profile_cache"]["deleted"]) if "infra_valhalla_profile_cache" in rep["by_category"] else 0
        print(
            f"=== [TOOL-DEVEX-03] DATALAKE CLEAN ({rep['mode'].upper()}) ===\nData dir   : {rep['data_dir']}\n"
            f"Candidates : {rep['candidates_count']} ({rep['reclaimable_gib']:.4f} GiB) | Deleted: {rep['deleted_count']} ({rep['freed_gib']:.4f} GiB)\n"
            f"Pinned     : {len(rep['pinned_protected'])} active | Broken pins: {len(rep['broken_pins'])}\n"
            f"Beta pins  : beta_pins={rep['beta_pins_count']} (deleted={bp_del}) | infra_valhalla_profile_cache={rep['infra_valhalla_profile_cache_count']} (deleted={pc_del})"
        )
        if rep["pinned_protected"]:
            pin_rows: List[Tuple[str, ...]] = [(str(p["dag"]), str(p["alias"]), str(p["target"]), str(p["lineage_chain"])) for p in rep["pinned_protected"]]
            print("Pinned Protected (Cascade):\n" + format_ascii_table(("DAG", "Alias", "Target", "Lineage Chain"), pin_rows))
        for bp in rep["broken_pins"]:
            print(f"WARN [BROKEN_PIN] {bp['dag']}/{bp['alias']} -> {bp['raw_target']}")
        rows: List[Tuple[str, ...]] = [(str(c), str(d["count"]), str(d["deleted"]), f"{d['gib']:.4f}") for c, d in sorted(rep["by_category"].items())]
        if rows:
            print(format_ascii_table(("Category", "Candidates", "Deleted", "Size (GiB)"), rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
