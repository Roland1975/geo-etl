# core/utils/time_capsule/capsule_lineage.py

from datetime import datetime, timezone
import hashlib, json, logging, os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest
from core.utils.dag.dag_registry import get_dag_spec
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.overture_v3_guard import compute_csv_content_sha256
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.time_capsule.capsule_traceability import resolve_run_traceability, resolve_v3_lineage_hashes

logger = logging.getLogger(__name__)

_DEFAULT_COMMERCIAL_TERRITORIES_CSV: str = "config/csv/commercial_territories_cfg.csv"
_DEFAULT_COMMERCIAL_PORTAL_ROUTING_CSV: str = "config/csv/commercial_portal_routing_cfg.csv"
_DEFAULT_COMMERCIAL_COLUMNS_CSV: str = "config/csv/commercial_columns_cfg.csv"


def compute_valhalla_graph_hash(tiles_hash: str, osm_pbf_hash: str, gtfs_bundle_hash: str, compiled_h3_res6_tiles: Sequence[str]) -> str:
    """[GLOBAL-ARC-4] [REG-VAL-11] Computes deterministic 16-hex SHA-256 fingerprint of the compiled Valhalla graph."""
    payload = json.dumps(
        {"compiled_h3_res6_tiles": sorted({str(t).strip().lower() for t in compiled_h3_res6_tiles if str(t).strip()}), "gtfs_bundle_hash": str(gtfs_bundle_hash).strip(), "osm_pbf_hash": str(osm_pbf_hash).strip(), "tiles_hash": str(tiles_hash).strip()},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def compute_cache_res6_hash(
    tiles_hash: str, gtfs_bundle_hash: str, profile_id: str, res6_scope: Sequence[str], table_dirs: Mapping[str, Path],
) -> str:
    """[GLOBAL-ARC-4] [REG-VAL-11] Computes O(1) metadata 16-hex SHA-256 fingerprint of H3 Res 6 cache partitions in scope."""
    scope_sorted = sorted({str(t).strip().lower() for t in res6_scope if str(t).strip()})
    tables_fp: Dict[str, Dict[str, Dict[str, int]]] = {}
    for tbl_name in sorted(table_dirs.keys()):
        parts = list_h3_res6_partitions(Path(table_dirs[tbl_name]))
        tbl_entries: Dict[str, Dict[str, int]] = {}
        for tile_hex in scope_sorted:
            if tile_hex not in parts: continue
            pq_path = parts[tile_hex]
            size_bytes, rows = -1, -1
            try:
                size_bytes = int(pq_path.stat().st_size)
                rows = int(pq.read_metadata(pq_path.as_posix()).num_rows)
            except (OSError, pa.ArrowInvalid, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Failed reading Parquet metadata for %s: %s", pq_path.as_posix(), exc)
            tbl_entries[tile_hex] = {"rows": rows, "size_bytes": size_bytes}
        tables_fp[str(tbl_name)] = tbl_entries
    payload = json.dumps(
        {"gtfs_bundle_hash": str(gtfs_bundle_hash).strip(), "profile": str(profile_id).strip(), "res6_scope": scope_sorted, "tables": tables_fp, "tiles_hash": str(tiles_hash).strip()},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def build_lineage_manifest(
    run_dir: Path, config: Mapping[str, Any], dag_name: Optional[str] = None, build_id: Optional[str] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-4] [REG-VAL-11] Builds the 28-key SSOT lineage_v1 manifest dictionary for a run capsule."""
    active_dag = str(get_dag_spec(dict(config), dag_name)["name"]) if "dags.registry" in config else str(dag_name or "iso").strip()

    overture_release = ""
    if active_dag == "overture" and "overture_fetch_raw.candidate_release" in config:
        overture_release = str(config["overture_fetch_raw.candidate_release"]).strip().strip('"').strip("'")
    elif "global.overture_release" in config:
        try: overture_release = resolve_active_overture_release(config)
        except (FileNotFoundError, KeyError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-4] Falling back to raw overture_release string: %s", exc)
            overture_release = str(config["global.overture_release"]).strip().strip('"').strip("'")

    overture_dataset = ""
    if active_dag == "overture" and "overture_fetch_raw.candidate_dataset" in config:
        overture_dataset = str(config["overture_fetch_raw.candidate_dataset"]).strip().strip('"').strip("'")
    elif "global.overture_source_dataset" in config:
        overture_dataset = str(config["global.overture_source_dataset"]).strip().strip('"').strip("'")

    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'") if "global.active_toi" in config else (str(config["global.toi_name"]).strip().strip('"').strip("'") if "global.toi_name" in config else "")

    prep_manifest: Optional[Dict[str, Any]] = None
    try: prep_manifest = load_infra_prepared_manifest(config)
    except (OSError, ValueError) as exc:
        logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Ignoring unreadable infra prepared manifest: %s", exc)

    drop_date = str(config["global.active_infra_drop"]).strip().strip('"').strip("'") if "global.active_infra_drop" in config else ""
    if not drop_date and isinstance(prep_manifest, dict) and "drop_id" in prep_manifest: drop_date = str(prep_manifest["drop_id"]).strip()
    if not drop_date and "global.osm_release" in config: drop_date = str(config["global.osm_release"]).strip().strip('"').strip("'")

    cache_info: Optional[Dict[str, Any]] = None
    if "global.active_gtfs_profile" in config and "global.valhalla_cache_dir" in config and "global.valhalla_cache_schema_version" in config:
        try: cache_info = resolve_valhalla_cache_paths(dict(config))
        except (FileNotFoundError, KeyError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Skipping Valhalla cache lineage resolution: %s", exc)

    tiles_hash = str(cache_info["tiles_hash"]).strip() if cache_info is not None else ""
    gtfs_bundle_hash = str(cache_info["gtfs_bundle_hash"]).strip() if cache_info is not None else ""
    profile = str(cache_info["profile_id"]).strip() if cache_info is not None else (str(config["global.active_gtfs_profile"]).strip().strip('"').strip("'") if "global.active_gtfs_profile" in config else "")
    osm_bundle_id = str(cache_info["osm_bundle_id"]).strip() if cache_info is not None else ""
    fp_manifest = cache_info["manifest"] if cache_info is not None and isinstance(cache_info["manifest"], dict) else None

    osm_pbf_hash = ""
    if isinstance(prep_manifest, dict) and "pbf_output_sha256" in prep_manifest and str(prep_manifest["pbf_output_sha256"]).strip() and (osm_bundle_id == "benelux_fr_de__osm" or not osm_bundle_id or fp_manifest is None):
        osm_pbf_hash = str(prep_manifest["pbf_output_sha256"]).strip()
    elif isinstance(fp_manifest, dict):
        if isinstance(fp_manifest.get("osm_pbf"), dict) and fp_manifest["osm_pbf"].get("sample_sha256"):
            osm_pbf_hash = str(fp_manifest["osm_pbf"]["sample_sha256"]).strip()
        elif isinstance(fp_manifest.get("osm_pbfs"), list):
            shas = sorted(str(it["sample_sha256"]).strip() for it in fp_manifest["osm_pbfs"] if isinstance(it, dict) and it.get("sample_sha256"))
            if shas: osm_pbf_hash = hashlib.sha256(json.dumps(shas, separators=(",", ":")).encode("utf-8")).hexdigest()

    res6_scope: List[str] = []
    if active_toi and "global.active_gtfs_profile" in config and (f"global.toi_{active_toi}" in config or "global.perimeters_toi_cfg_csv" in config):
        try: res6_scope = compute_toi_required_h3_res6(config, toi_slug=active_toi)
        except (FileNotFoundError, KeyError, ValueError) as exc:
            logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Skipping res6_scope resolution for '%s': %s", active_toi, exc)

    compiled_h3_res6_tiles: List[str] = []
    cache_hash_dirs: Dict[str, Path] = {}
    v3_info: Optional[Dict[str, Any]] = None
    if cache_info is not None:
        try: v3_info = resolve_valhalla_v3_cache_paths(dict(config))
        except (FileNotFoundError, KeyError, ValueError): v3_info = None
        v3_dirs: Dict[str, Path] = {
            "edges_res11_cache": Path(v3_info["edges_res11_dir"]), "macro_edges_res9_cache": Path(v3_info["macro_edges_res9_dir"]),
            "shared_isochrones": Path(v3_info["shared_isochrones_dir"]), "transit_isochrones": Path(v3_info["transit_isochrones_dir"]),
            "transit_probes_res9_cache": Path(v3_info["transit_probes_res9_dir"]),
        } if v3_info is not None else {}
        has_v3 = v3_info is not None and (
            Path(v3_info["manifest_path"]).is_file()
            or Path(v3_info["profile_manifest_path"]).is_file()
            or any(bool(list_h3_res6_partitions(d)) for d in v3_dirs.values())
        )
        if has_v3 and v3_info is not None:
            v3_cm: Dict[str, Any] = {}; v3_pm: Dict[str, Any] = {}
            for dst_d, src_p in ((v3_cm, Path(v3_info["manifest_path"])), (v3_pm, Path(v3_info["profile_manifest_path"]))):
                if src_p.is_file():
                    try:
                        loaded_d = json.loads(src_p.read_text(encoding="utf-8"))
                        if isinstance(loaded_d, dict): dst_d.update(loaded_d)
                    except (OSError, ValueError) as exc:
                        logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Ignoring unreadable v3 manifest %s: %s", src_p, exc)
            sh_e = v3_cm.get("tables", {}).get("shared_isochrones") if isinstance(v3_cm.get("tables"), dict) else None
            tr_e = v3_pm.get("tables", {}).get("transit_isochrones") if isinstance(v3_pm.get("tables"), dict) else None
            sh_tm: Dict[str, Any] = sh_e["tiles"] if isinstance(sh_e, dict) and isinstance(sh_e.get("tiles"), dict) else {}
            tr_tm: Dict[str, Any] = tr_e["tiles"] if isinstance(tr_e, dict) and isinstance(tr_e.get("tiles"), dict) else {}
            sh_parts, tr_parts = list_h3_res6_partitions(v3_dirs["shared_isochrones"]), list_h3_res6_partitions(v3_dirs["transit_isochrones"])
            sh_ok = {t for t, m in sh_tm.items() if isinstance(m, dict) and t in sh_parts and m.get("status") in ("complete", "partial")} if sh_tm else set(sh_parts)
            tr_ok = {t for t, m in tr_tm.items() if isinstance(m, dict) and t in tr_parts and m.get("status") in ("complete", "partial")} if tr_tm else set(tr_parts)
            compiled_h3_res6_tiles = sorted(sh_ok & tr_ok) if (sh_ok and tr_ok) else sorted(sh_ok | tr_ok)
            cache_hash_dirs = v3_dirs
        else:
            disk_parts = list_h3_res6_partitions(Path(cache_info["isochrones_res9_dir"]))
            prof_manifest_p = Path(cache_info["profile_manifest_path"])
            valid_tiles: List[str] = []
            if prof_manifest_p.is_file():
                try:
                    loaded_pm = json.loads(prof_manifest_p.read_text(encoding="utf-8"))
                    iso_entry = loaded_pm.get("tables", {}).get("valhalla_isochrones_res9") if isinstance(loaded_pm, dict) and isinstance(loaded_pm.get("tables"), dict) else None
                    tiles_meta = iso_entry.get("tiles") if isinstance(iso_entry, dict) else None
                    if isinstance(tiles_meta, dict):
                        valid_tiles = [t for t, m in tiles_meta.items() if isinstance(m, dict) and t in disk_parts and m.get("status") in ("complete", "partial")]
                except (OSError, ValueError) as exc:
                    logger.warning("[GLOBAL-ARC-4] [REG-VAL-11] Ignoring unreadable profile manifest %s: %s", prof_manifest_p, exc)
            compiled_h3_res6_tiles = sorted(valid_tiles) if valid_tiles else sorted(disk_parts.keys())
            cache_hash_dirs = {
                "edges_res11_cache": Path(cache_info["edges_res11_dir"]), "macro_edges_res9_cache": Path(cache_info["macro_edges_res9_dir"]),
                "transit_probes_res9_cache": Path(cache_info["transit_probes_res9_dir"]), "valhalla_isochrones_res9": Path(cache_info["isochrones_res9_dir"]),
            }

    valhalla_graph_hash = compute_valhalla_graph_hash(tiles_hash, osm_pbf_hash, gtfs_bundle_hash, compiled_h3_res6_tiles) if tiles_hash else ""
    cache_res6_hash = compute_cache_res6_hash(tiles_hash, gtfs_bundle_hash, profile, res6_scope, cache_hash_dirs) if cache_info is not None and tiles_hash else ""

    pinned_baseline_run = str(config["global.pinned_baseline_run"]).strip().strip('"').strip("'") if "global.pinned_baseline_run" in config else ""
    pinned_graph_hash = str(config["global.pinned_graph_hash"]).strip().strip('"').strip("'") if "global.pinned_graph_hash" in config else ""
    pinned_res6_scope: List[str] = []
    if "global.pinned_res6_scope" in config:
        raw_pin = config["global.pinned_res6_scope"]
        if isinstance(raw_pin, (list, tuple, set)):
            pinned_res6_scope = sorted({str(t).strip().lower() for t in raw_pin if str(t).strip()})
        else:
            raw_pin_s = str(raw_pin).strip().strip('"').strip("'")
            if raw_pin_s: pinned_res6_scope = sorted({t.strip().lower() for t in raw_pin_s.split(",") if t.strip()})

    trace = resolve_run_traceability(build_id_override=build_id)
    v3_hashes = resolve_v3_lineage_hashes(config, overture_release=overture_release, overture_dataset=overture_dataset, v3_info=v3_info)
    manifest: Dict[str, Any] = {
        "schema_version": "lineage_v1", "build_id": trace["build_id"], "lot_id": trace["lot_id"],
        "batch_id": trace["batch_id"], "git_commit": trace["git_commit"], "run_id": Path(run_dir).name,
        "dag_name": active_dag, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "overture_release": overture_release, "overture_dataset": overture_dataset,
        "overture_run_id": Path(run_dir).name if active_dag == "overture" else v3_hashes["overture_run_id"],
        "drop_date": drop_date,
        "osm_bundle_id": osm_bundle_id, "osm_pbf_hash": osm_pbf_hash, "gtfs_bundle_hash": gtfs_bundle_hash,
        "tiles_hash": tiles_hash, "valhalla_graph_hash": valhalla_graph_hash, "cache_res6_hash": cache_res6_hash,
        "osm_graph_hash": v3_hashes["osm_graph_hash"], "overture_origins_hash": v3_hashes["overture_origins_hash"],
        "overture_targets_hash": v3_hashes["overture_targets_hash"], "routing_cfg_hash": v3_hashes["routing_cfg_hash"],
        "profile": profile, "active_toi": active_toi, "res6_scope": res6_scope,
        "pinned_baseline_run": pinned_baseline_run, "pinned_graph_hash": pinned_graph_hash, "pinned_res6_scope": pinned_res6_scope,
    }
    if active_dag == "exports":
        raw_parent = str(config["exp_build_canonical_packs.parent_iso_run"]).strip().strip('"').strip("'") if "exp_build_canonical_packs.parent_iso_run" in config and str(config["exp_build_canonical_packs.parent_iso_run"]).strip() else (str(config["global.parent_iso_run"]).strip().strip('"').strip("'") if "global.parent_iso_run" in config and str(config["global.parent_iso_run"]).strip() else "")
        parent_iso_run_id = ""
        parent_dir: Optional[Path] = None
        p_lin: Optional[Dict[str, Any]] = None
        if raw_parent:
            try:
                cand_dir = resolve_run_dir(config, run_override=raw_parent, dag_name="iso", error_tag="[GLOBAL-ARC-4] [REG-EXP-01]")
                cand_dag: Optional[str] = None
                lin_file = cand_dir / "lineage_manifest.json"
                if lin_file.is_file():
                    try:
                        loaded_lin = json.loads(lin_file.read_text(encoding="utf-8"))
                        if isinstance(loaded_lin, dict):
                            p_lin = loaded_lin
                            if p_lin.get("dag_name") is not None:
                                cand_dag = str(p_lin["dag_name"]).strip()
                    except (OSError, ValueError) as exc:
                        logger.warning("[GLOBAL-ARC-4] [REG-EXP-01] Ignoring unreadable parent ISO lineage '%s': %s", cand_dir.as_posix(), exc)
                if (cand_dag is not None and cand_dag != "iso") or (not cand_dir.name.startswith("ISO_") and cand_dag != "iso"):
                    logger.warning("[GLOBAL-ARC-4] [REG-EXP-01] Ignoring non-ISO parent capsule '%s' (dag_name=%r); falling back to raw parent_iso_run_id.", cand_dir.name, cand_dag)
                    parent_dir, p_lin, parent_iso_run_id = None, None, Path(raw_parent).name
                else:
                    parent_dir, parent_iso_run_id = cand_dir, cand_dir.name
            except (FileNotFoundError, KeyError, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-4] [REG-EXP-01] Falling back to raw parent_iso_run_id for '%s': %s", raw_parent, exc)
                parent_iso_run_id = Path(raw_parent).name
        if parent_dir is not None and isinstance(p_lin, dict):
            for k in ("overture_release", "overture_dataset", "overture_run_id", "drop_date", "osm_bundle_id", "osm_pbf_hash", "gtfs_bundle_hash", "tiles_hash", "valhalla_graph_hash", "cache_res6_hash", "osm_graph_hash", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash", "profile", "active_toi"):
                if str(p_lin.get(k) or "").strip(): manifest[k] = str(p_lin[k]).strip()
            if isinstance(p_lin.get("res6_scope"), list) and p_lin["res6_scope"]: manifest["res6_scope"] = [str(t).strip().lower() for t in p_lin["res6_scope"] if str(t).strip()]
        catalog_version = str(config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'") if "exp_build_canonical_packs.catalog_version" in config and str(config["exp_build_canonical_packs.catalog_version"]).strip() else (str(config["global.catalog_version"]).strip().strip('"').strip("'") if "global.catalog_version" in config and str(config["global.catalog_version"]).strip() else "")
        terr_p = Path(str(config["exp_build_canonical_packs.commercial_territories_cfg_csv"]).strip().strip('"').strip("'")) if "exp_build_canonical_packs.commercial_territories_cfg_csv" in config and str(config["exp_build_canonical_packs.commercial_territories_cfg_csv"]).strip() else Path(_DEFAULT_COMMERCIAL_TERRITORIES_CSV)
        routes_p = Path(str(config["exp_build_canonical_packs.commercial_portal_routing_cfg_csv"]).strip().strip('"').strip("'")) if "exp_build_canonical_packs.commercial_portal_routing_cfg_csv" in config and str(config["exp_build_canonical_packs.commercial_portal_routing_cfg_csv"]).strip() else Path(_DEFAULT_COMMERCIAL_PORTAL_ROUTING_CSV)
        cols_p = Path(str(config["exp_build_canonical_packs.commercial_columns_cfg_csv"]).strip().strip('"').strip("'")) if "exp_build_canonical_packs.commercial_columns_cfg_csv" in config and str(config["exp_build_canonical_packs.commercial_columns_cfg_csv"]).strip() else Path(_DEFAULT_COMMERCIAL_COLUMNS_CSV)
        terr_sha = compute_csv_content_sha256(terr_p) if terr_p.is_file() else ""
        if not terr_sha: logger.warning("[GLOBAL-ARC-4] [REG-EXP-01] Missing territories CSV for lineage hash: %s", terr_p.as_posix())
        commercial_catalog_sha256 = ""
        if terr_sha and routes_p.is_file() and cols_p.is_file():
            cat_payload = json.dumps({"columns_sha256": compute_csv_content_sha256(cols_p), "portal_routing_sha256": compute_csv_content_sha256(routes_p), "territories_sha256": terr_sha}, sort_keys=True, separators=(",", ":")).encode("utf-8")
            commercial_catalog_sha256 = hashlib.sha256(cat_payload).hexdigest()
        else:
            logger.warning("[GLOBAL-ARC-4] [REG-EXP-01] Incomplete commercial CSV set for commercial_catalog_sha256 (%s, %s, %s).", terr_p.as_posix(), routes_p.as_posix(), cols_p.as_posix())
        sandbox_digest = str(config["exp_validate_sandbox_and_publish.sandbox_image_digest"]).strip().strip('"').strip("'") if "exp_validate_sandbox_and_publish.sandbox_image_digest" in config and str(config["exp_validate_sandbox_and_publish.sandbox_image_digest"]).strip() else (str(config["global.sandbox_image_digest"]).strip().strip('"').strip("'") if "global.sandbox_image_digest" in config and str(config["global.sandbox_image_digest"]).strip() else os.environ.get("GEO_SANDBOX_IMAGE_DIGEST", "").strip())
        manifest.update({"parent_iso_run_id": parent_iso_run_id, "catalog_version": catalog_version, "territories_cfg_sha256": terr_sha, "commercial_catalog_sha256": commercial_catalog_sha256, "sandbox_image_digest": sandbox_digest})
    return manifest


def write_capsule_lineage_manifest(run_dir: Path, config: Mapping[str, Any], dag_name: Optional[str] = None, build_id: Optional[str] = None) -> Path:
    """[GLOBAL-ARC-4] [GLOBAL-ARC-27] Atomically persists <run_dir>/lineage_manifest.json (lineage_v1) via os.replace()."""
    run_path = Path(run_dir); run_path.mkdir(parents=True, exist_ok=True)
    target_path = run_path / "lineage_manifest.json"
    payload = json.dumps(build_lineage_manifest(run_path, config, dag_name=dag_name, build_id=build_id), indent=2, sort_keys=True) + "\n"
    tmp_path = target_path.parent / f".{target_path.name}.tmp.{os.getpid()}"
    try:
        tmp_path.write_text(payload, encoding="utf-8"); os.replace(tmp_path, target_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True); logger.error(f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Failed writing lineage manifest {target_path}: {exc}")
        raise RuntimeError(f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Failed writing lineage manifest {target_path}: {exc}") from exc
    return target_path
