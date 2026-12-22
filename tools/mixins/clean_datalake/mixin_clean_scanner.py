# tools/mixins/clean_datalake/mixin_clean_scanner.py

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from core.utils.dag.pin_resolver import BETA_ID_RE
from core.utils.utils_dag_routing import list_registered_dags

logger = logging.getLogger(__name__)

_CFG_PATHS: Tuple[Tuple[str, str], ...] = (
    ("runs_dir", "global.output_base_dir"),
    ("ov_base", "global.overture_base_dir"),
    ("ov_manifest", "global.overture_manifest_path"),
    ("inf_manifest", "global.infra_manifest_path"),
    ("vcache_dir", "global.valhalla_cache_dir"),
    ("vtiles_dir", "global.valhalla_tiles_base_dir"),
    ("gtfs_dir", "global.gtfs_patched_base_dir"),
    ("tb_dir", "global.transit_baseline_dir"),
    ("raw_drops_dir", "global.infra_raw_drops_dir"),
    ("prep_drops_dir", "global.infra_prepared_dir"),
    ("maps_dir", "global.infra_maps_dir"),
    ("metrics_dir", "global.metrics_dir"),
)


class CleanScannerMixin:
    """[TOOL-DEVEX-03] [GLOBAL-ARC-27] [GLOBAL-ARC-52] Confined Data Lake path resolver and candidate scanner."""

    @staticmethod
    def _path_size_bytes(path: Path) -> int:
        if path.is_symlink():
            return 0
        return (
            int(path.lstat().st_size)
            if path.is_file()
            else sum(
                int(os.lstat(os.path.join(r, f)).st_size)
                for r, _, fs in os.walk(path, followlinks=False)
                for f in fs
                if os.path.lexists(os.path.join(r, f))
            )
        )

    @staticmethod
    def _assert_confined(target: Path, data_root: Path) -> None:
        if target.is_symlink() or not target.parent.resolve().is_relative_to(data_root) or not target.resolve().is_relative_to(data_root) or target.resolve() == data_root:
            logger.error("[TOOL-DEVEX-03] [GLOBAL-ARC-27] Refusing path outside data_dir confinement: '%s' (data_root='%s').", target.as_posix(), data_root.as_posix())
            raise ValueError(f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] Refusing path outside data_dir confinement: '{target.as_posix()}' (data_root='{data_root.as_posix()}').")

    def _resolve_paths(self: Any, data_dir: Optional[Union[str, Path]]) -> Dict[str, Any]:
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

    def _scan_candidates(
        self: Any,
        paths: Dict[str, Any],
        wl: Dict[str, Set[str]],
        include_archives: bool,
        purge_old_drops: bool,
    ) -> List[Tuple[str, Path]]:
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
        for cat, fdir, pat, keep in (
            ("overture_manifests", ov_mroot / "releases", "*.json", wl["overture_releases"]),
            ("overture_manifests", ov_mroot / "revisions", "OVERTURE_REV_*.json", wl["overture_revisions"]),
            ("infra_revisions", inf_mroot / "revisions", "REV_*.json", wl["infra_revisions"]),
        ):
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
        pins_root = paths["data_dir"] / "pins"
        if pins_root.is_dir():
            kept_betas = wl["kept_betas"]
            found.extend(
                ("beta_pins", p)
                for p in sorted(pins_root.iterdir())
                if p.is_dir() and not p.is_symlink() and BETA_ID_RE.match(p.name) and p.name not in kept_betas
            )
        if paths["vcache_dir"].is_dir():
            for cdir in sorted(paths["vcache_dir"].iterdir()):
                if not cdir.is_dir() or cdir.is_symlink() or cdir.name not in wl["infra_valhalla_cache"]:
                    continue
                prof_root = cdir / "profiles"
                if not prof_root.is_dir():
                    continue
                for pdir in sorted(prof_root.iterdir()):
                    if not pdir.is_dir() or pdir.is_symlink() or pdir.name.startswith("."):
                        continue
                    gtfs_hash = ""
                    pm_path = pdir / "profile_cache_manifest.json"
                    if pm_path.is_file():
                        try:
                            pdoc = json.loads(pm_path.read_text(encoding="utf-8"))
                            if isinstance(pdoc, dict):
                                gtfs_hash = str(pdoc.get("gtfs_bundle_hash") or "").strip()
                        except (OSError, json.JSONDecodeError) as exc:
                            logger.warning("WARN [TOOL-DEVEX-03] Unreadable profile_cache_manifest '%s': %s", pm_path.as_posix(), exc)
                    if not gtfs_hash and "__" in pdir.name:
                        gtfs_hash = pdir.name.rsplit("__", 1)[1].strip()
                    if gtfs_hash and gtfs_hash not in wl["infra_gtfs"]:
                        found.append(("infra_valhalla_profile_cache", pdir))
        for _cat, cand in found:
            self._assert_confined(cand, paths["data_root"])
        return found
