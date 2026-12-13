# core/utils/dag/pin_resolver.py

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

VALID_PIN_DAGS: Tuple[str, ...] = ("overture", "infra", "iso", "exports")
PIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
PIN_PREFIX = "pin:"


def validate_pin_alias(alias: str, dag_name: Optional[str] = None) -> str:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Validates a pin alias and optional DAG name (Fail-Fast)."""
    clean = str(alias).strip()
    if not clean or ".." in clean or not PIN_NAME_RE.match(clean):
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin alias %r.", alias)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin alias {alias!r} (expected ^[a-z0-9][a-z0-9_.-]{{0,63}}$ without '..').")
    if dag_name is not None:
        clean_dag = str(dag_name).strip().lower()
        if clean_dag not in VALID_PIN_DAGS:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG %r.", dag_name)
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")
    return clean


def resolve_pin_path(
    ref: str, data_dir: Path, dag_name: Optional[str] = None, allow_bare_alias: bool = False,
) -> Optional[Path]:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Resolves pin:<alias>, pin:<dag>/<alias>, or bare alias under data/pins/."""
    raw = str(ref).strip().strip('"').strip("'")
    if not raw:
        return None
    is_explicit = raw.startswith(PIN_PREFIX)
    eff_dag = str(dag_name).strip().lower() if (dag_name is not None and str(dag_name).strip()) else None
    if eff_dag is not None and eff_dag not in VALID_PIN_DAGS:
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG %r.", dag_name)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")

    if is_explicit:
        body = raw[len(PIN_PREFIX):].strip()
        if "/" in body:
            parts = body.split("/")
            if len(parts) != 2:
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Malformed pin reference %r.", ref)
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Malformed pin reference {ref!r} (expected pin:<alias> or pin:<dag>/<alias>).")
            dag_part, alias_part = parts[0].strip().lower(), parts[1].strip()
            clean_alias = validate_pin_alias(alias_part, dag_name=dag_part)
            if eff_dag is not None and eff_dag != dag_part:
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin DAG mismatch for %r (expected '%s').", ref, eff_dag)
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin DAG mismatch for {ref!r}: expected '{eff_dag}', got '{dag_part}'.")
            eff_dag = dag_part
        else:
            clean_alias = validate_pin_alias(body, dag_name=eff_dag)
    else:
        if not allow_bare_alias or ".." in raw or not PIN_NAME_RE.match(raw):
            return None
        clean_alias = validate_pin_alias(raw, dag_name=eff_dag)

    pins_root = Path(data_dir) / "pins"
    dags = [eff_dag] if eff_dag else list(VALID_PIN_DAGS)
    matches: List[Tuple[str, Path]] = [(d, pins_root / d / clean_alias) for d in dags if (pins_root / d / clean_alias).is_symlink() or (pins_root / d / clean_alias).exists()]
    if not matches:
        if is_explicit:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: %r in %s.", ref, pins_root.as_posix())
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: {ref!r} (searched '{pins_root.as_posix()}').")
        return None
    if len(matches) > 1:
        found_dags = [d for d, _ in matches]
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Ambiguous pin alias '%s' across DAGs %s.", clean_alias, found_dags)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Ambiguous pin alias '{clean_alias}' across DAGs {found_dags} (specify dag or pin:<dag>/<alias>).")

    _matched_dag, pin_link = matches[0]
    if not pin_link.is_symlink():
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin entry is not a symlink: '%s'.", pin_link.as_posix())
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin entry is not a symlink: '{pin_link.as_posix()}'.")
    raw_target = os.readlink(pin_link)
    if Path(raw_target).is_absolute():
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Absolute pin symlink forbidden: '%s' -> '%s'.", pin_link.as_posix(), raw_target)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Absolute pin symlink target forbidden: '{pin_link.as_posix()}' -> '{raw_target}'.")
    data_root, resolved = Path(data_dir).resolve(), pin_link.resolve()
    if not resolved.is_relative_to(data_root) or resolved == data_root:
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unconfined pin symlink: '%s' -> '%s'.", pin_link.as_posix(), resolved.as_posix())
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin symlink escapes data_dir confinement: '{pin_link.as_posix()}' -> '{resolved.as_posix()}'.")
    if not resolved.exists():
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken pin symlink: '%s' -> '%s'.", pin_link.as_posix(), raw_target)
        raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken pin symlink '{pin_link.as_posix()}' -> '{raw_target}'.")
    return resolved


def list_all_pins(data_dir: Path, dag_name: Optional[str] = None) -> List[Dict[str, Any]]:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inventories symlinks under data/pins/ with status, lineage chain, and size."""
    eff_dag = str(dag_name).strip().lower() if (dag_name is not None and str(dag_name).strip()) else None
    if eff_dag is not None and eff_dag not in VALID_PIN_DAGS:
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG %r.", dag_name)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")
    data_root, pins_root = Path(data_dir).resolve(), Path(data_dir) / "pins"
    dags = [eff_dag] if eff_dag else list(VALID_PIN_DAGS)
    rows: List[Dict[str, Any]] = []
    for d in dags:
        dag_dir = pins_root / d
        if not dag_dir.is_dir():
            continue
        for link in sorted(dag_dir.iterdir(), key=lambda p: p.name):
            if not link.is_symlink():
                continue
            raw_target = os.readlink(link)
            is_relative, resolved = (not Path(raw_target).is_absolute()), link.resolve()
            is_confined = resolved.is_relative_to(data_root) and resolved != data_root
            ok = is_relative and is_confined and resolved.exists()
            target_rel = resolved.relative_to(data_root).as_posix() if is_confined else raw_target
            lineage_chain, size_bytes = "-", 0
            if ok:
                if resolved.is_dir() and (resolved / "lineage_manifest.json").is_file():
                    try:
                        doc = json.loads((resolved / "lineage_manifest.json").read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        logger.warning("WARN [TOOL-DEVEX-14] Unreadable lineage_manifest.json in pin '%s/%s': %s", d, link.name, exc)
                        doc = {}
                    parts: List[str] = []
                    if isinstance(doc, dict):
                        for lbl, keys in (("parent", ("parent_iso_run_id",)), ("rel", ("overture_release",)), ("drop", ("drop_date",)), ("tiles", ("tiles_hash", "valhalla_graph_hash"))):
                            val = next((str(doc.get(k) or "").strip() for k in keys if str(doc.get(k) or "").strip()), "")
                            if val:
                                parts.append(f"{lbl}={val}")
                    lineage_chain = " | ".join(parts) if parts else resolved.name
                elif resolved.is_file() and resolved.suffix == ".json":
                    try:
                        doc = json.loads(resolved.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        logger.warning("WARN [TOOL-DEVEX-14] Unreadable JSON target in pin '%s/%s': %s", d, link.name, exc)
                        doc = {}
                    parts = []
                    if isinstance(doc, dict):
                        parts.append(f"rev={str(doc.get('revision_id') or '').strip() or resolved.stem}")
                        for lbl, keys in (("rel", ("overture_release",)), ("drop", ("drop_date",)), ("tiles", ("tiles_hash", "graph_hash"))):
                            val = next((str(doc.get(k) or "").strip() for k in keys if str(doc.get(k) or "").strip()), "")
                            if val:
                                parts.append(f"{lbl}={val}")
                    lineage_chain = " | ".join(parts) if parts else f"rev={resolved.stem}"
                else:
                    lineage_chain = f"release={resolved.name}"
                size_bytes = int(resolved.lstat().st_size) if resolved.is_file() else sum(
                    int(os.lstat(os.path.join(r, fn)).st_size)
                    for r, _, fs in os.walk(resolved, followlinks=False) for fn in fs if os.path.lexists(os.path.join(r, fn))
                )
            rows.append({
                "dag": d, "alias": link.name, "pin_path": link.as_posix(), "raw_target": raw_target,
                "resolved_path": resolved.as_posix(), "target_rel": target_rel, "status": "OK" if ok else "BROKEN",
                "is_relative": is_relative, "is_confined": is_confined, "lineage_chain": lineage_chain,
                "size_bytes": size_bytes, "size_gib": round(size_bytes / float(1024 ** 3), 4),
            })
    return rows


def collect_pinned_cascade_whitelist(
    data_dir: Path,
    infra_revisions_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-14] Computes transitive Data Lake whitelist protection for all active pins under data/pins/."""
    wl: Dict[str, Set[str]] = {
        k: set() for k in ("overture_releases", "overture_revisions", "infra_revisions", "infra_valhalla_cache", "infra_valhalla_tiles", "infra_gtfs", "drops", "runs")
    }
    pins = list_all_pins(data_dir)
    pinned_protected: List[Dict[str, Any]] = []
    broken_pins: List[Dict[str, Any]] = []
    capsule_queue: List[Path] = []
    rev_dir = Path(infra_revisions_dir) if infra_revisions_dir is not None else (Path(data_dir) / "infra" / "manifests" / "revisions")
    rev_docs: List[Tuple[str, Dict[str, Any]]] = []
    if rev_dir.is_dir():
        for rp in sorted(rev_dir.glob("REV_*.json")):
            try:
                rdoc = json.loads(rp.read_text(encoding="utf-8"))
                if isinstance(rdoc, dict):
                    rev_docs.append((rp.stem, rdoc))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable INFRA revision '%s': %s", rp.as_posix(), exc)

    for pin in pins:
        if pin["status"] != "OK":
            logger.warning("WARN [BROKEN_PIN] [TOOL-DEVEX-14] Broken or unconfined pin '%s/%s' -> '%s'", pin["dag"], pin["alias"], pin["raw_target"])
            broken_pins.append({"dag": pin["dag"], "alias": pin["alias"], "raw_target": pin["raw_target"], "pin_path": pin["pin_path"]})
            continue
        pinned_protected.append({"dag": pin["dag"], "alias": pin["alias"], "target": pin["target_rel"], "lineage_chain": pin["lineage_chain"]})
        resolved, dag = Path(pin["resolved_path"]), pin["dag"]
        if dag == "overture":
            (wl["runs"] if resolved.name.startswith("OVERTURE_") else wl["overture_releases"]).add(resolved.name)
        elif dag == "exports":
            wl["runs"].add(resolved.name)
            mpath = resolved / "lineage_manifest.json"
            if mpath.is_file():
                try:
                    edoc = json.loads(mpath.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("WARN [TOOL-DEVEX-14] Unreadable exports lineage_manifest '%s': %s", mpath.as_posix(), exc)
                    edoc = {}
                parent_id = str(edoc.get("parent_iso_run_id") or "").strip() if isinstance(edoc, dict) else ""
                if parent_id:
                    wl["runs"].add(parent_id)
                    for cand in (Path(data_dir) / "runs" / "iso" / parent_id, Path(data_dir) / "runs" / parent_id):
                        if cand.is_dir():
                            capsule_queue.append(cand)
                            break
        elif dag == "iso":
            capsule_queue.append(resolved)
        elif dag == "infra":
            if resolved.is_file() and resolved.suffix == ".json":
                wl["infra_revisions"].add(resolved.stem)
                try:
                    idoc = json.loads(resolved.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("WARN [TOOL-DEVEX-14] Unreadable infra revision pin '%s': %s", resolved.as_posix(), exc)
                    idoc = {}
                if isinstance(idoc, dict):
                    arts: Dict[str, Any] = idoc["active_artifacts"] if isinstance(idoc.get("active_artifacts"), dict) else {}
                    for k, bucket in (("producer_run_id", "runs"), ("overture_release", "overture_releases"), ("drop_date", "drops"), ("tiles_hash", "infra_valhalla_tiles"), ("graph_hash", "infra_valhalla_tiles"), ("gtfs_bundle_hash", "infra_gtfs")):
                        val = str(idoc.get(k) or "").strip()
                        if val:
                            wl[bucket].add(val)
                    osm_b, osm_h = str(idoc.get("osm_bundle_id") or "").strip(), str(idoc.get("osm_graph_hash") or "").strip()
                    if osm_b and osm_h:
                        wl["infra_valhalla_cache"].add(f"{osm_b}__{osm_h}")
                    for ak, bucket in (("valhalla_tiles", "infra_valhalla_tiles"), ("gtfs_patched", "infra_gtfs"), ("transit_baseline", "infra_gtfs"), ("valhalla_v3_cache", "infra_valhalla_cache"), ("valhalla_cache", "infra_valhalla_cache")):
                        av = str(arts.get(ak) or "").strip()
                        if av:
                            wl[bucket].add(Path(av).name)
            elif resolved.is_dir():
                capsule_queue.append(resolved)

    seen_caps: Set[Path] = set()
    for cap in capsule_queue:
        cap_res = cap.resolve()
        if cap_res in seen_caps:
            continue
        seen_caps.add(cap_res)
        wl["runs"].add(cap.name)
        mpath = cap / "lineage_manifest.json"
        if not mpath.is_file():
            continue
        try:
            doc = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("WARN [TOOL-DEVEX-14] Unreadable capsule lineage_manifest '%s': %s", mpath.as_posix(), exc)
            continue
        if not isinstance(doc, dict):
            continue
        for k, bucket in (("overture_release", "overture_releases"), ("tiles_hash", "infra_valhalla_tiles"), ("valhalla_graph_hash", "infra_valhalla_tiles"), ("gtfs_bundle_hash", "infra_gtfs"), ("drop_date", "drops")):
            val = str(doc.get(k) or "").strip()
            if val:
                wl[bucket].add(val)
        osm_b, osm_h, t_h, vgh, gtfs_h = (str(doc.get(k) or "").strip() for k in ("osm_bundle_id", "osm_graph_hash", "tiles_hash", "valhalla_graph_hash", "gtfs_bundle_hash"))
        if osm_b and osm_h:
            wl["infra_valhalla_cache"].add(f"{osm_b}__{osm_h}")
        if osm_b and t_h:
            wl["infra_valhalla_cache"].add(f"{osm_b}__{t_h}")
        match_th = t_h or vgh
        if match_th:
            for rev_stem, rdoc in rev_docs:
                r_th, r_gh = str(rdoc.get("tiles_hash") or rdoc.get("graph_hash") or "").strip(), str(rdoc.get("gtfs_bundle_hash") or "").strip()
                if r_th == match_th and (not gtfs_h or not r_gh or r_gh == gtfs_h):
                    wl["infra_revisions"].add(rev_stem)
                    prod_run = str(rdoc.get("producer_run_id") or "").strip()
                    if prod_run:
                        wl["runs"].add(prod_run)
    return {"whitelist": wl, "pinned_protected": pinned_protected, "broken_pins": broken_pins, "static_protected": {(Path(data_dir) / "pins").as_posix()}}
