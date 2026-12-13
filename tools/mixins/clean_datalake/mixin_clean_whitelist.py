# tools/mixins/clean_datalake/mixin_clean_whitelist.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

from core.utils.utils_dag_routing import collect_pinned_cascade_whitelist

logger = logging.getLogger(__name__)


class CleanWhitelistMixin:
    """[TOOL-DEVEX-03] [TOOL-DEVEX-14] [GLOBAL-ARC-27] V3 whitelist builder with transitive pin cascade protection."""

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

    def _collect_whitelist(
        self: Any,
        paths: Dict[str, Any],
        keep_runs: Set[str],
        keep_infra_revs: Set[str],
        strict_active_only: bool = False,
    ) -> Tuple[Dict[str, Set[str]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        rev_keys: Tuple[str, ...] = ("revision_id",) if strict_active_only else ("revision_id", "previous_revision_id")
        ov_doc = self._read_json(paths["ov_manifest"])
        keep_ov_rel: Set[str] = ({str(ov_doc.get("active_release") or "").strip()} - {""}) | (
            {(paths["ov_base"] / "active").resolve().name} if (paths["ov_base"] / "active").is_symlink() else set()
        )
        keep_ov_revs: Set[str] = {str(ov_doc.get(k) or "").strip() for k in rev_keys} - {""}
        inf_doc, inf_mroot = self._read_json(paths["inf_manifest"]), paths["inf_manifest"].parent
        prof_docs = [self._read_json(p) for p in sorted((inf_mroot / "profiles").glob("*.json"))] if (inf_mroot / "profiles").is_dir() else []

        pin_cascade = collect_pinned_cascade_whitelist(paths["data_dir"], infra_revisions_dir=inf_mroot / "revisions")
        pin_wl: Dict[str, Set[str]] = pin_cascade["whitelist"]
        pinned_protected: List[Dict[str, Any]] = list(pin_cascade["pinned_protected"])
        broken_pins: List[Dict[str, Any]] = list(pin_cascade["broken_pins"])
        pin_static: Set[str] = set(pin_cascade["static_protected"])

        eff_inf_revs: Set[str] = (
            set(keep_infra_revs)
            | ({str(d.get(k) or "").strip() for d in (inf_doc, *prof_docs) for k in rev_keys} - {""})
            | pin_wl["infra_revisions"]
        )
        rev_docs = [self._read_json(inf_mroot / "revisions" / f"{r}.json") for r in sorted(eff_inf_revs)]
        keep_tiles: Set[str] = {(paths["vtiles_dir"] / "active").resolve().name} if (paths["vtiles_dir"] / "active").is_symlink() else set()
        keep_gtfs: Set[str] = set()
        keep_cache: Set[str] = set()
        for doc in (d for d in (inf_doc, *prof_docs, *rev_docs) if d):
            arts: Dict[str, Any] = doc["active_artifacts"] if isinstance(doc.get("active_artifacts"), dict) else {}
            keep_tiles.update(
                ({str(doc.get(k) or "").strip() for k in ("tiles_hash", "graph_hash")} - {""})
                | {Path(str(arts[k]).strip()).name for k in ("valhalla_tiles",) if str(arts.get(k) or "").strip()}
            )
            keep_gtfs.update(
                ({str(doc.get("gtfs_bundle_hash") or "").strip()} - {""})
                | {Path(str(arts[k]).strip()).name for k in ("gtfs_patched", "transit_baseline") if str(arts.get(k) or "").strip()}
            )
            osm_b, osm_h, v3_a = (
                str(doc.get("osm_bundle_id") or "").strip(),
                str(doc.get("osm_graph_hash") or "").strip(),
                str(arts.get("valhalla_v3_cache") or "").strip(),
            )
            is_v3 = (
                str(doc.get("v3_cache_layout") or "").strip() == "h3_res6_v3"
                or str(doc.get("cache_layout") or "").strip() == "h3_res6_v3"
                or bool(v3_a or osm_h)
            )
            c_art, c_h = (v3_a, osm_h) if is_v3 else (str(arts.get("valhalla_cache") or "").strip(), str(doc.get("tiles_hash") or doc.get("graph_hash") or "").strip())
            keep_cache.update(({Path(c_art).name} if c_art else set()) | ({f"{osm_b}__{c_h}"} if osm_b and c_h else set()))
        keep_drops: Set[str] = ({paths["active_drop"]} - {""}) | (
            {(paths["prep_drops_dir"] / "active").resolve().name} if (paths["prep_drops_dir"] / "active").is_symlink() else set()
        )
        eff_runs: Set[str] = set(keep_runs) | ({str(inf_doc.get("producer_run_id") or "").strip()} - {""})
        exp_active_link = paths["data_dir"] / "exports" / "active"
        if exp_active_link.is_symlink():
            exp_resolved = exp_active_link.resolve()
            if exp_resolved.exists() and exp_resolved.is_relative_to(paths["data_root"]):
                exp_run_dir = (
                    exp_resolved.parent
                    if (exp_resolved.name.startswith("release_") and exp_resolved.parent.is_dir())
                    else (exp_resolved.parent if (not exp_resolved.name.startswith("EXP_") and (exp_resolved.parent / "lineage_manifest.json").is_file()) else exp_resolved)
                )
                eff_runs.add(exp_run_dir.name)
                parent_iso_id = str(self._read_json(exp_run_dir / "lineage_manifest.json").get("parent_iso_run_id") or "").strip()
                if parent_iso_id:
                    eff_runs.add(parent_iso_id)
                    p_iso_lin = self._read_json(paths["runs_dir"] / "iso" / parent_iso_id / "lineage_manifest.json")
                    if p_iso_lin:
                        for lk, bucket in (("overture_release", keep_ov_rel), ("drop_date", keep_drops), ("tiles_hash", keep_tiles), ("valhalla_graph_hash", keep_tiles), ("gtfs_bundle_hash", keep_gtfs)):
                            if str(p_iso_lin.get(lk) or "").strip():
                                bucket.add(str(p_iso_lin[lk]).strip())
                        p_osmb, p_osmh = str(p_iso_lin.get("osm_bundle_id") or "").strip(), str(p_iso_lin.get("osm_graph_hash") or "").strip()
                        if p_osmb and p_osmh:
                            keep_cache.add(f"{p_osmb}__{p_osmh}")
        wl: Dict[str, Set[str]] = {
            "overture_releases": keep_ov_rel | pin_wl["overture_releases"],
            "overture_revisions": keep_ov_revs | pin_wl["overture_revisions"],
            "infra_revisions": eff_inf_revs | pin_wl["infra_revisions"],
            "infra_valhalla_cache": keep_cache | pin_wl["infra_valhalla_cache"],
            "infra_valhalla_tiles": keep_tiles | pin_wl["infra_valhalla_tiles"],
            "infra_gtfs": keep_gtfs | pin_wl["infra_gtfs"],
            "drops": keep_drops | pin_wl["drops"],
            "runs": eff_runs | pin_wl["runs"],
            "static_protected": {paths["maps_dir"].as_posix(), paths["metrics_dir"].as_posix()} | pin_static,
        }
        return wl, pinned_protected, broken_pins
