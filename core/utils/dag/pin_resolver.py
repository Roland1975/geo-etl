# core/utils/dag/pin_resolver.py

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

PIN_DAG_KEYS: Tuple[str, ...] = ("overture_raw", "overture", "infra", "iso", "exports")
VALID_PIN_DAGS: Tuple[str, ...] = PIN_DAG_KEYS
_LEGACY_PIN_DAGS: Tuple[str, ...] = ("overture", "infra", "iso", "exports")
RELEASE_ID_RE = re.compile(r"^v\d+\.\d{2}$")
BETA_ID_RE = re.compile(r"^v\d+\.\d{2}_beta\d{3}$")
PIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
PIN_PREFIX, LATEST_LINK_NAME, SENTINELS_DIRNAME = "pin:", "latest", "sentinels"
RELEASE_MANIFEST_FILENAME, RELEASE_SCHEMA_VERSION = "release.json", "release_pin_v1"


def validate_pin_alias(alias: str, dag_name: Optional[str] = None) -> str:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Validates a pin alias and optional DAG name (Fail-Fast)."""
    clean = str(alias).strip()
    if not clean or ".." in clean or not PIN_NAME_RE.match(clean):
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin alias {alias!r} (expected ^[a-z0-9][a-z0-9_.-]{{0,63}}$ without '..').")
    if dag_name is not None and str(dag_name).strip().lower() not in VALID_PIN_DAGS:
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")
    return clean


def resolve_pin_path(
    ref: str, data_dir: Path, dag_name: Optional[str] = None, allow_bare_alias: bool = False,
) -> Optional[Path]:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Resolves Git-like pin:{release|latest}/{dag}, pin:sentinels/{name}, or temporary legacy pin."""
    raw = str(ref).strip().strip('"').strip("'")
    if not raw: return None
    is_explicit = raw.startswith(PIN_PREFIX)
    eff_dag = str(dag_name).strip().lower() if (dag_name is not None and str(dag_name).strip()) else None
    if eff_dag is not None and eff_dag not in VALID_PIN_DAGS:
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")
    data_root, pins_root = Path(data_dir).resolve(), Path(data_dir) / "pins"
    pin_link, rel_head, rel_dag = None, None, None

    if is_explicit:
        body = raw[len(PIN_PREFIX):].strip()
        if not body or ".." in body: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin reference {ref!r}.")
        if "/" in body:
            parts = body.split("/")
            if len(parts) != 2: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Malformed pin reference {ref!r} (expected pin:<release|latest>/<dag> or pin:sentinels/<name>).")
            head, tail = parts[0].strip(), parts[1].strip()
            if head.lower() == SENTINELS_DIRNAME:
                if eff_dag is not None and eff_dag != "iso": raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Sentinel pin {ref!r} requires dag 'iso', got '{eff_dag}'.")
                pin_link = pins_root / SENTINELS_DIRNAME / validate_pin_alias(tail)
            elif head == LATEST_LINK_NAME or RELEASE_ID_RE.match(head) or BETA_ID_RE.match(head):
                dag_part = tail.lower()
                if dag_part not in PIN_DAG_KEYS: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {tail!r} in {ref!r} (expected one of {list(PIN_DAG_KEYS)}).")
                if eff_dag is not None and eff_dag != dag_part: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin DAG mismatch for {ref!r}: expected '{eff_dag}', got '{dag_part}'.")
                rel_head, rel_dag = head, dag_part
            else:
                dag_part = head.lower()
                clean_alias = validate_pin_alias(tail, dag_name=dag_part)
                if eff_dag is not None and eff_dag != dag_part: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin DAG mismatch for {ref!r}: expected '{eff_dag}', got '{dag_part}'.")
                pin_link = pins_root / dag_part / clean_alias
        elif body == LATEST_LINK_NAME or RELEASE_ID_RE.match(body) or BETA_ID_RE.match(body):
            if eff_dag is None: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Release pin {ref!r} requires explicit dag_name or '/<dag>' suffix.")
            rel_head, rel_dag = body, eff_dag
        else:
            clean_alias = validate_pin_alias(body, dag_name=eff_dag)
            matches = [(d, pins_root / d / clean_alias) for d in ([eff_dag] if eff_dag else list(_LEGACY_PIN_DAGS)) if (pins_root / d / clean_alias).is_symlink() or (pins_root / d / clean_alias).exists()]
            if not matches: raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: {ref!r} (searched '{pins_root.as_posix()}').")
            if len(matches) > 1: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Ambiguous pin alias '{clean_alias}' across DAGs {[d for d, _ in matches]}.")
            pin_link = matches[0][1]
    else:
        if not allow_bare_alias or ".." in raw or not PIN_NAME_RE.match(raw): return None
        if raw == LATEST_LINK_NAME or RELEASE_ID_RE.match(raw) or BETA_ID_RE.match(raw):
            if eff_dag is None: return None
            rel_head, rel_dag = raw, eff_dag
        else:
            matches = [(d, pins_root / d / raw) for d in ([eff_dag] if eff_dag else list(_LEGACY_PIN_DAGS)) if (pins_root / d / raw).is_symlink() or (pins_root / d / raw).exists()]
            if not matches: return None
            if len(matches) > 1: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Ambiguous pin alias '{raw}' across DAGs {[d for d, _ in matches]}.")
            pin_link = matches[0][1]

    if rel_head is not None and rel_dag is not None:
        if rel_head == LATEST_LINK_NAME:
            lat_link = pins_root / LATEST_LINK_NAME
            if not lat_link.is_symlink():
                if not is_explicit: return None
                if lat_link.exists(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Latest pointer is not a symlink: '{lat_link.as_posix()}'.")
                raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Latest release pin not found: '{lat_link.as_posix()}'.")
            lat_raw = os.readlink(lat_link)
            if Path(lat_raw).is_absolute(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Absolute latest symlink forbidden: '{lat_link.as_posix()}' -> '{lat_raw}'.")
            lat_res = lat_link.resolve()
            if not lat_res.is_relative_to(pins_root.resolve()) or not lat_res.exists(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken or unconfined latest symlink: '{lat_link.as_posix()}' -> '{lat_raw}'.")
            pin_link = lat_res / rel_dag
        else:
            pin_link = pins_root / rel_head / rel_dag

    if pin_link is None or not (pin_link.is_symlink() or pin_link.exists()):
        if not is_explicit: return None
        raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: {ref!r} (expected '{pin_link.as_posix() if pin_link else pins_root.as_posix()}').")
    if not pin_link.is_symlink(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin entry is not a symlink: '{pin_link.as_posix()}'.")
    raw_target = os.readlink(pin_link)
    if Path(raw_target).is_absolute(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Absolute pin symlink target forbidden: '{pin_link.as_posix()}' -> '{raw_target}'.")
    resolved = pin_link.resolve()
    if not resolved.is_relative_to(data_root) or resolved == data_root: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin symlink escapes data_dir confinement: '{pin_link.as_posix()}' -> '{resolved.as_posix()}'.")
    if not resolved.exists(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken pin symlink '{pin_link.as_posix()}' -> '{raw_target}'.")
    return resolved


def list_all_pins(
    data_dir: Path, dag_name: Optional[str] = None, release_filter: Optional[str] = None, include_betas: bool = True,
) -> List[Dict[str, Any]]:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inventories Git-like release/beta, sentinel, and temporary legacy pins under data/pins/."""
    eff_dag = str(dag_name).strip().lower() if (dag_name is not None and str(dag_name).strip()) else None
    if eff_dag is not None and eff_dag not in VALID_PIN_DAGS: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag_name!r} (expected one of {list(VALID_PIN_DAGS)}).")
    eff_rel = str(release_filter).strip() if (release_filter is not None and str(release_filter).strip()) else None
    data_root, pins_root = Path(data_dir).resolve(), Path(data_dir) / "pins"
    if not pins_root.is_dir(): return []
    lat_link = pins_root / LATEST_LINK_NAME
    latest_name = lat_link.resolve().name if (lat_link.is_symlink() and not Path(os.readlink(lat_link)).is_absolute() and lat_link.resolve().is_relative_to(pins_root.resolve())) else None
    queue: List[Tuple[str, Optional[str], str, bool, str, str, Path, Dict[str, Any]]] = []
    for entry in sorted(pins_root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir(): continue
        is_rel, is_beta = bool(RELEASE_ID_RE.match(entry.name)), bool(BETA_ID_RE.match(entry.name))
        if not (is_rel or is_beta) or (is_beta and not include_betas) or (eff_rel is not None and entry.name != eff_rel): continue
        rdoc: Dict[str, Any] = {}
        if (mp := entry / RELEASE_MANIFEST_FILENAME).is_file():
            try:
                loaded = json.loads(mp.read_text(encoding="utf-8"))
                rdoc = loaded if isinstance(loaded, dict) else {}
            except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable release.json '%s': %s", mp.as_posix(), exc)
        r_status = str(rdoc.get("status") or ("BETA" if is_beta else "RELEASE")).strip().upper()
        own_set = set(rdoc.get("own") or []) if isinstance(rdoc.get("own"), list) else set()
        raw_inh = rdoc.get("inherited")
        inh_map: Dict[str, Any] = raw_inh if isinstance(raw_inh, dict) else {}
        for dk in ([eff_dag] if eff_dag else list(PIN_DAG_KEYS)):
            if not (lk := entry / dk).is_symlink(): continue
            raw_pdoc = rdoc.get(dk)
            pdoc: Dict[str, Any] = raw_pdoc if isinstance(raw_pdoc, dict) else {}
            queue.append(("beta" if is_beta else "release", entry.name, r_status, (not is_beta) and (latest_name == entry.name), dk, f"{entry.name}/{dk}", lk, {
                "ownership": "OWN" if dk in own_set else ("INH" if dk in inh_map else "-"), "parent": rdoc.get("parent"), "promotion_mode": rdoc.get("promotion_mode"),
                "source_run_id": pdoc.get("source_run_id"), "build_id": pdoc.get("build_id") or rdoc.get("build_id"),
                "git_commit": pdoc.get("git_commit") or rdoc.get("git_commit"), "pinned_at": rdoc.get("created_at"),
            }))

    sent_dir = pins_root / SENTINELS_DIRNAME
    if sent_dir.is_dir() and (eff_rel is None or eff_rel == SENTINELS_DIRNAME) and (eff_dag is None or eff_dag == "iso"):
        queue.extend(("sentinel", SENTINELS_DIRNAME, "SENTINEL", False, "iso", lk.name, lk, {"ownership": "OWN"}) for lk in sorted(sent_dir.iterdir(), key=lambda p: p.name) if lk.is_symlink())
    if eff_rel is None:
        for dk in ([eff_dag] if (eff_dag in _LEGACY_PIN_DAGS) else (list(_LEGACY_PIN_DAGS) if eff_dag is None else [])):
            if (pins_root / dk).is_dir():
                queue.extend(("legacy", None, "LEGACY", False, dk, lk.name, lk, {"ownership": "-"}) for lk in sorted((pins_root / dk).iterdir(), key=lambda p: p.name) if lk.is_symlink())

    rows: List[Dict[str, Any]] = []
    for kind, rel_id, rel_status, is_lat, d, alias, link, meta in queue:
        raw_target = os.readlink(link)
        is_relative, resolved = (not Path(raw_target).is_absolute()), link.resolve()
        is_confined = resolved.is_relative_to(data_root) and resolved != data_root
        ok = is_relative and is_confined and resolved.exists()
        target_rel = resolved.relative_to(data_root).as_posix() if is_confined else raw_target
        lineage_chain, size_bytes = "-", 0
        src_id, b_id, g_id, p_at = meta.get("source_run_id"), meta.get("build_id"), meta.get("git_commit"), meta.get("pinned_at")
        if ok:
            doc: Dict[str, Any] = {}
            is_lin, is_json = resolved.is_dir() and (resolved / "lineage_manifest.json").is_file(), resolved.is_file() and resolved.suffix == ".json"
            if is_lin or is_json:
                try:
                    loaded = json.loads(((resolved / "lineage_manifest.json") if is_lin else resolved).read_text(encoding="utf-8"))
                    doc = loaded if isinstance(loaded, dict) else {}
                except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable manifest in pin '%s': %s", alias, exc)
            if is_lin:
                if kind == "sentinel":
                    src_id, b_id, g_id = src_id or str(doc.get("run_id") or resolved.name).strip(), b_id or (str(doc.get("build_id") or "").strip() or None), g_id or (str(doc.get("git_commit") or "").strip() or None)
                parts = [f"{lbl}={val}" for lbl, ks in (("parent", ("parent_iso_run_id",)), ("ov", ("overture_run_id",)), ("rel", ("overture_release",)), ("drop", ("drop_date",)), ("tiles", ("tiles_hash", "valhalla_graph_hash"))) if (val := next((str(doc.get(k) or "").strip() for k in ks if str(doc.get(k) or "").strip()), ""))]
                lineage_chain = " | ".join(parts) if parts else resolved.name
            elif is_json:
                parts = [f"rev={str(doc.get('revision_id') or '').strip() or resolved.stem}"] + [f"{lbl}={val}" for lbl, ks in (("rel", ("overture_release",)), ("drop", ("drop_date",)), ("tiles", ("tiles_hash", "graph_hash"))) if (val := next((str(doc.get(k) or "").strip() for k in ks if str(doc.get(k) or "").strip()), ""))]
                lineage_chain = " | ".join(parts)
            else:
                lineage_chain = f"release={resolved.name}"
            size_bytes = int(resolved.lstat().st_size) if resolved.is_file() else sum(int(os.lstat(os.path.join(r, fn)).st_size) for r, _, fs in os.walk(resolved, followlinks=False) for fn in fs if os.path.lexists(os.path.join(r, fn)))
        rows.append({
            "kind": kind, "release_id": rel_id, "release_status": rel_status, "is_latest": is_lat, "ownership": meta.get("ownership", "-"),
            "parent": meta.get("parent"), "promotion_mode": meta.get("promotion_mode"), "dag": d, "alias": alias, "pin_path": link.as_posix(),
            "raw_target": raw_target, "resolved_path": resolved.as_posix(), "target_rel": target_rel, "status": "OK" if ok else "BROKEN",
            "is_relative": is_relative, "is_confined": is_confined, "lineage_chain": lineage_chain, "size_bytes": size_bytes,
            "size_gib": round(size_bytes / float(1024 ** 3), 4), "source_run_id": src_id, "build_id": b_id, "git_commit": g_id, "pinned_at": p_at,
        })
    return rows


def collect_pinned_cascade_whitelist(
    data_dir: Path, infra_revisions_dir: Optional[Path] = None, keep_betas: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-14] Computes 5-DAG transitive Data Lake whitelist protection for RELEASE, kept BETA, sentinels, and legacy pins."""
    wl: Dict[str, Set[str]] = {k: set() for k in ("overture_releases", "overture_revisions", "infra_revisions", "infra_valhalla_cache", "infra_valhalla_tiles", "infra_gtfs", "drops", "runs")}
    keep_beta_set: Set[str] = {str(b).strip() for b in (keep_betas or ()) if str(b).strip()}
    pins_root = Path(data_dir) / "pins"
    beta_purgeable: List[Dict[str, Any]] = []
    if pins_root.is_dir():
        for bdir in sorted(pins_root.iterdir(), key=lambda p: p.name):
            if bdir.is_symlink() or not bdir.is_dir() or not BETA_ID_RE.match(bdir.name) or bdir.name in keep_beta_set: continue
            bdoc: Dict[str, Any] = {}
            if (bmp := bdir / RELEASE_MANIFEST_FILENAME).is_file():
                try:
                    loaded = json.loads(bmp.read_text(encoding="utf-8"))
                    bdoc = loaded if isinstance(loaded, dict) else {}
                except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable beta release.json '%s': %s", bmp.as_posix(), exc)
            beta_purgeable.append({"release_id": bdir.name, "parent": bdoc.get("parent"), "pin_dir": bdir.as_posix(), "own": list(bdoc.get("own") or []) if isinstance(bdoc.get("own"), list) else [], "created_at": bdoc.get("created_at")})

    pinned_protected: List[Dict[str, Any]] = []
    broken_pins: List[Dict[str, Any]] = []
    capsule_queue: List[Path] = []
    rev_dir = Path(infra_revisions_dir) if infra_revisions_dir is not None else (Path(data_dir) / "infra" / "manifests" / "revisions")
    rev_docs: List[Tuple[str, Dict[str, Any]]] = []
    if rev_dir.is_dir():
        for rp in sorted(rev_dir.glob("REV_*.json")):
            try:
                if isinstance(rdoc := json.loads(rp.read_text(encoding="utf-8")), dict): rev_docs.append((rp.stem, rdoc))
            except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable INFRA revision '%s': %s", rp.as_posix(), exc)

    for pin in list_all_pins(data_dir, include_betas=True):
        if pin["kind"] == "beta" and str(pin["release_id"] or "") not in keep_beta_set: continue
        if pin["status"] != "OK":
            logger.warning("WARN [BROKEN_PIN] [TOOL-DEVEX-14] Broken or unconfined pin '%s/%s' -> '%s'", pin["dag"], pin["alias"], pin["raw_target"])
            broken_pins.append({"dag": pin["dag"], "alias": pin["alias"], "raw_target": pin["raw_target"], "pin_path": pin["pin_path"], "release_id": pin["release_id"], "kind": pin["kind"]}); continue
        pinned_protected.append({"dag": pin["dag"], "alias": pin["alias"], "target": pin["target_rel"], "lineage_chain": pin["lineage_chain"], "release_id": pin["release_id"], "kind": pin["kind"]})
        resolved, dag = Path(pin["resolved_path"]), pin["dag"]
        if dag == "overture_raw": wl["overture_releases"].add(resolved.name)
        elif dag == "overture": capsule_queue.append(resolved) if resolved.name.startswith("OVERTURE_") else wl["overture_releases"].add(resolved.name)
        elif dag == "exports":
            wl["runs"].add(resolved.name)
            if (mpath := resolved / "lineage_manifest.json").is_file():
                try: edoc = json.loads(mpath.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable exports lineage_manifest '%s': %s", mpath.as_posix(), exc); edoc = {}
                if isinstance(edoc, dict):
                    if parent_id := str(edoc.get("parent_iso_run_id") or "").strip():
                        wl["runs"].add(parent_id)
                        for cand in (Path(data_dir) / "runs" / "iso" / parent_id, Path(data_dir) / "runs" / parent_id):
                            if cand.is_dir(): capsule_queue.append(cand); break
                    if ov_rid := str(edoc.get("overture_run_id") or "").strip():
                        wl["runs"].add(ov_rid)
                        if (ov_c := Path(data_dir) / "runs" / "overture" / ov_rid).is_dir(): capsule_queue.append(ov_c)
        elif dag == "iso": capsule_queue.append(resolved)
        elif dag == "infra" and resolved.is_file() and resolved.suffix == ".json":
            wl["infra_revisions"].add(resolved.stem)
            try: idoc = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable infra revision pin '%s': %s", resolved.as_posix(), exc); idoc = {}
            if isinstance(idoc, dict):
                arts: Dict[str, Any] = idoc["active_artifacts"] if isinstance(idoc.get("active_artifacts"), dict) else {}
                for k, bkt in (("producer_run_id", "runs"), ("overture_release", "overture_releases"), ("drop_date", "drops"), ("tiles_hash", "infra_valhalla_tiles"), ("graph_hash", "infra_valhalla_tiles"), ("gtfs_bundle_hash", "infra_gtfs")):
                    if val := str(idoc.get(k) or "").strip(): wl[bkt].add(val)
                osm_b, osm_h = str(idoc.get("osm_bundle_id") or "").strip(), str(idoc.get("osm_graph_hash") or "").strip()
                if osm_b and osm_h: wl["infra_valhalla_cache"].add(f"{osm_b}__{osm_h}")
                for ak, bkt in (("valhalla_tiles", "infra_valhalla_tiles"), ("gtfs_patched", "infra_gtfs"), ("transit_baseline", "infra_gtfs"), ("valhalla_v3_cache", "infra_valhalla_cache"), ("valhalla_cache", "infra_valhalla_cache")):
                    if av := str(arts.get(ak) or "").strip(): wl[bkt].add(Path(av).name)
        elif dag == "infra" and resolved.is_dir(): capsule_queue.append(resolved)

    seen_caps: Set[Path] = set()
    q_idx = 0
    while q_idx < len(capsule_queue):
        cap = capsule_queue[q_idx]; q_idx += 1
        if (cap_res := cap.resolve()) in seen_caps: continue
        seen_caps.add(cap_res); wl["runs"].add(cap.name)
        if not (mpath := cap / "lineage_manifest.json").is_file(): continue
        try: doc = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc: logger.warning("WARN [TOOL-DEVEX-14] Unreadable capsule lineage_manifest '%s': %s", mpath.as_posix(), exc); continue
        if not isinstance(doc, dict): continue
        for k, bkt in (("overture_release", "overture_releases"), ("overture_revision_id", "overture_revisions"), ("tiles_hash", "infra_valhalla_tiles"), ("valhalla_graph_hash", "infra_valhalla_tiles"), ("gtfs_bundle_hash", "infra_gtfs"), ("drop_date", "drops")):
            if val := str(doc.get(k) or "").strip(): wl[bkt].add(val)
        if cap.name.startswith("OVERTURE_") and (rev_id := str(doc.get("revision_id") or "").strip()): wl["overture_revisions"].add(rev_id)
        if ov_rid := str(doc.get("overture_run_id") or "").strip():
            wl["runs"].add(ov_rid)
            if (ov_c := Path(data_dir) / "runs" / "overture" / ov_rid).is_dir(): capsule_queue.append(ov_c)
        osm_b, osm_h, t_h, vgh, gtfs_h = (str(doc.get(k) or "").strip() for k in ("osm_bundle_id", "osm_graph_hash", "tiles_hash", "valhalla_graph_hash", "gtfs_bundle_hash"))
        if osm_b and osm_h: wl["infra_valhalla_cache"].add(f"{osm_b}__{osm_h}")
        if osm_b and t_h: wl["infra_valhalla_cache"].add(f"{osm_b}__{t_h}")
        if match_th := (t_h or vgh):
            for rev_stem, rdoc in rev_docs:
                r_th, r_gh = str(rdoc.get("tiles_hash") or rdoc.get("graph_hash") or "").strip(), str(rdoc.get("gtfs_bundle_hash") or "").strip()
                if r_th == match_th and (not gtfs_h or not r_gh or r_gh == gtfs_h):
                    wl["infra_revisions"].add(rev_stem)
                    if prod_run := str(rdoc.get("producer_run_id") or "").strip(): wl["runs"].add(prod_run)
    return {"whitelist": wl, "pinned_protected": pinned_protected, "broken_pins": broken_pins, "beta_purgeable": beta_purgeable, "static_protected": {pins_root.as_posix()}}
