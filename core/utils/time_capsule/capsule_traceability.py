# core/utils/time_capsule/capsule_traceability.py

import json
import logging
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, Mapping, Optional

from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.logging.cli_doc_consolidator import resolve_current_build_id

logger = logging.getLogger(__name__)
_LOT_ID_RE = re.compile(r"lot(\d+)(?:\.(\d+))?")
_PIPE_BUILD_ID_RE = re.compile(r"^\s*build_id:\s*([^\s#]+)", re.MULTILINE)


def resolve_git_commit_sha(root_dir: Path = Path(".")) -> str:
    """[GLOBAL-ARC-4] [TOOL-DEVEX-07] Resolves the short Git HEAD commit SHA without ever raising."""
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root_dir), capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("[GLOBAL-ARC-4] Unable to resolve Git HEAD SHA in %s: %s", root_dir, exc)
    return ""


def resolve_run_traceability(
    root_dir: Path = Path("."),
    build_id_override: Optional[str] = None,
    batch_id_override: Optional[str] = None,
) -> Dict[str, str]:
    """[GLOBAL-ARC-4] [TOOL-DEVEX-07] Resolves build_id, lot_id, batch_id and git_commit for run/infra/overture manifests."""
    git_commit = resolve_git_commit_sha(root_dir)
    build_id = str(build_id_override or "").strip() or os.environ.get("GEO_ETL_BUILD_ID", "").strip() or resolve_current_build_id(root_dir=root_dir)
    raw_batch = str(batch_id_override or "").strip() or os.environ.get("GEO_ETL_BATCH_ID", "").strip()
    batch_id = raw_batch if raw_batch else (f"manual@{git_commit}" if git_commit else "manual")
    lot_match = (_LOT_ID_RE.search(raw_batch) if raw_batch else None) or _LOT_ID_RE.search(build_id)
    lot_id = f"lot{lot_match.group(1)}.{lot_match.group(2) if lot_match.group(2) is not None else '0'}" if lot_match is not None else "manual"
    return {"build_id": build_id, "lot_id": lot_id, "batch_id": batch_id, "git_commit": git_commit}


def resolve_v3_lineage_hashes(
    config: Mapping[str, Any],
    overture_release: str = "",
    overture_dataset: str = "",
    v3_info: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    """[GLOBAL-ARC-4] [REG-VAL-11] [REG-DL-03] Resolves the 4 V3 lineage hashes plus overture_run_id deterministically without cross-release contamination."""
    eff_v3: Optional[Dict[str, Any]] = dict(v3_info) if v3_info is not None else None
    if eff_v3 is None and "global.active_gtfs_profile" in config and "global.valhalla_cache_dir" in config and "global.valhalla_cache_schema_version" in config:
        try: eff_v3 = resolve_valhalla_v3_cache_paths(dict(config))
        except (FileNotFoundError, KeyError, ValueError) as exc:
            logger.debug("[GLOBAL-ARC-4] [REG-VAL-11] Skipping v3 cache path resolution: %s", exc)

    im_doc: Dict[str, Any] = {}
    if "global.infra_manifest_path" in config:
        im_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        if im_p.is_file():
            try:
                raw_im = json.loads(im_p.read_text(encoding="utf-8"))
                if isinstance(raw_im, dict): im_doc = raw_im
            except (OSError, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Ignoring unreadable infra manifest %s: %s", im_p, exc)

    cm_doc: Dict[str, Any] = {}; pm_doc: Dict[str, Any] = {}
    if eff_v3 is not None:
        for dst_d, path_k in ((cm_doc, "manifest_path"), (pm_doc, "profile_manifest_path")):
            raw_p = str(eff_v3.get(path_k) or "").strip()
            if raw_p and Path(raw_p).is_file():
                try:
                    loaded = json.loads(Path(raw_p).read_text(encoding="utf-8"))
                    if isinstance(loaded, dict): dst_d.update(loaded)
                except (OSError, ValueError) as exc:
                    logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Ignoring unreadable v3 manifest %s: %s", raw_p, exc)

    osm_graph_hash = str(eff_v3.get("osm_graph_hash") or "").strip().lower() if eff_v3 is not None else ""
    if not osm_graph_hash: osm_graph_hash = str(im_doc.get("osm_graph_hash") or "").strip().lower()

    routing_cfg_hash = ""
    if "infra_build_routing_pillars.macro_rare_radii_m" in config:
        try: routing_cfg_hash = str(compute_infra_routing_cfg_hash(config) or "").strip().lower()
        except (FileNotFoundError, KeyError, ValueError) as exc:
            logger.debug("[GLOBAL-ARC-4] [REG-VAL-11] Skipping compute_infra_routing_cfg_hash: %s", exc)
    if not routing_cfg_hash: routing_cfg_hash = str(cm_doc.get("routing_cfg_hash") or pm_doc.get("routing_cfg_hash") or "").strip().lower()
    if not routing_cfg_hash: routing_cfg_hash = str(im_doc.get("routing_cfg_hash") or "").strip().lower()

    raw_rel = str(overture_release or "").strip().strip('"').strip("'")
    if not raw_rel and "global.overture_release" in config:
        raw_rel = str(config["global.overture_release"]).strip().strip('"').strip("'")
    if raw_rel.lower() == "active":
        try: ov_rel = str(resolve_active_overture_release(config) or "").strip()
        except (FileNotFoundError, KeyError, ValueError): ov_rel = ""
    else:
        ov_rel = raw_rel

    ov_ds = str(overture_dataset or "").strip().strip('"').strip("'")
    if not ov_ds and "global.overture_source_dataset" in config:
        ov_ds = str(config["global.overture_source_dataset"]).strip().strip('"').strip("'")
    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'") if "global.active_toi" in config else (str(config["global.toi_name"]).strip().strip('"').strip("'") if "global.toi_name" in config else "")

    orig_h, tgt_h, ov_run_id, eff_ds = "", "", "", ov_ds
    ov_base: Optional[Path] = None
    if "global.overture_base_dir" in config and ov_rel:
        ov_base = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        if (not eff_ds or not (ov_base / ov_rel / eff_ds).is_dir()) and active_toi and (ov_base / ov_rel / active_toi).is_dir():
            eff_ds = active_toi

    if ov_rel and "global.overture_manifest_path" in config:
        om_p = Path(str(config["global.overture_manifest_path"]).strip().strip('"').strip("'"))
        if om_p.is_file():
            try:
                om_doc = json.loads(om_p.read_text(encoding="utf-8"))
                om_ds_map = om_doc.get("datasets") if isinstance(om_doc, dict) else None
                if isinstance(om_doc, dict) and str(om_doc.get("active_release") or "").strip() == ov_rel and isinstance(om_ds_map, dict):
                    ds_key = ov_ds if ov_ds in om_ds_map else (eff_ds if eff_ds in om_ds_map else "")
                    ds_ent = om_ds_map.get(ds_key) if ds_key else None
                    if isinstance(ds_ent, dict):
                        orig_h = str(ds_ent.get("overture_origins_hash") or "").strip().lower()
                        tgt_h = str(ds_ent.get("overture_targets_hash") or "").strip().lower()
                        ov_run_id = str(ds_ent.get("derived_run_id") or "").strip()
            except (OSError, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-4] [REG-DL-03] Ignoring unreadable overture manifest %s: %s", om_p, exc)

    if (not orig_h or not tgt_h or not ov_run_id) and ov_base is not None and eff_ds:
        if (ds_man_p := ov_base / ov_rel / eff_ds / "dataset_manifest.json").is_file():
            try:
                ds_doc = json.loads(ds_man_p.read_text(encoding="utf-8"))
                if isinstance(ds_doc, dict):
                    if not orig_h: orig_h = str(ds_doc.get("overture_origins_hash") or "").strip().lower()
                    if not tgt_h: tgt_h = str(ds_doc.get("overture_targets_hash") or "").strip().lower()
                    if not ov_run_id: ov_run_id = str(ds_doc.get("derived_run_id") or "").strip()
            except (OSError, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-4] [REG-DL-03] Ignoring unreadable dataset manifest %s: %s", ds_man_p, exc)

    im_rel, im_ds = str(im_doc.get("overture_release") or "").strip(), str(im_doc.get("overture_dataset") or "").strip()
    if (not orig_h or not tgt_h or not ov_run_id) and im_doc and (not ov_rel or ov_rel == im_rel) and (not ov_ds or ov_ds == im_ds or (eff_ds and eff_ds == im_ds)):
        if not orig_h: orig_h = str(im_doc.get("overture_origins_hash") or "").strip().lower()
        if not tgt_h: tgt_h = str(im_doc.get("overture_targets_hash") or "").strip().lower()
        if not ov_run_id: ov_run_id = str(im_doc.get("overture_run_id") or "").strip()
    if not orig_h or not tgt_h:
        for src_doc in (cm_doc, pm_doc):
            if not src_doc: continue
            src_rel = str(src_doc.get("overture_release") or "").strip()
            if not ov_rel or src_rel == ov_rel or (not src_rel and (not im_rel or im_rel == ov_rel)):
                if not orig_h: orig_h = str(src_doc.get("overture_origins_hash") or "").strip().lower()
                if not tgt_h: tgt_h = str(src_doc.get("overture_targets_hash") or "").strip().lower()
    return {
        "osm_graph_hash": osm_graph_hash, "overture_origins_hash": orig_h,
        "overture_targets_hash": tgt_h, "routing_cfg_hash": routing_cfg_hash, "overture_run_id": ov_run_id,
    }


def extract_capsule_traceability_fields(
    run_dir: Path,
    manifest: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    """[GLOBAL-ARC-4] [TOOL-DEVEX-07] Extracts build_id, lot_id, batch_id and git_commit from a capsule with historical fallback."""
    doc: Dict[str, Any] = dict(manifest) if manifest is not None else {}
    if manifest is None and (lin_p := Path(run_dir) / "lineage_manifest.json").is_file():
        try:
            loaded = json.loads(lin_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict): doc = loaded
        except (OSError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-4] Ignoring unreadable lineage manifest %s: %s", lin_p, exc)

    build_id, lot_id = str(doc.get("build_id") or "").strip(), str(doc.get("lot_id") or "").strip()
    batch_id, git_commit = str(doc.get("batch_id") or "").strip(), str(doc.get("git_commit") or "").strip()
    if not build_id and (pipe_p := Path(run_dir) / "yaml" / "pipeline.yaml").is_file():
        try:
            with pipe_p.open("r", encoding="utf-8", errors="replace") as fh:
                head_txt = "".join(fh.readline() for _ in range(30))
            if (m_pipe := _PIPE_BUILD_ID_RE.search(head_txt)) is not None:
                build_id = m_pipe.group(1).strip().strip('"').strip("'")
        except OSError as exc:
            logger.warning("[GLOBAL-ARC-4] Ignoring unreadable pipeline.yaml %s: %s", pipe_p, exc)

    if not lot_id:
        non_manual_batch = batch_id if (batch_id and not batch_id.lower().startswith("manual")) else ""
        if (lot_match := (_LOT_ID_RE.search(non_manual_batch) if non_manual_batch else None) or _LOT_ID_RE.search(build_id)) is not None:
            lot_id = f"lot{lot_match.group(1)}.{lot_match.group(2) if lot_match.group(2) is not None else '0'}"
    return {"build_id": build_id, "lot_id": lot_id, "batch_id": batch_id, "git_commit": git_commit}
