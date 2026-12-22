# core/utils/dag/overture_v3_guard.py

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.dag_overture_derived import resolve_overture_derived_root

logger = logging.getLogger(__name__)
_ACCEPTED_DERIVED_CODECS = ("SNAPPY", "NONE", "ZSTD")
_REQ_DIV_KEYS = ("L1_country", "L2_region", "L3_admin", "L4_locality", "L5_neighborhood", "division_h3_res9_bridge", "country_envelopes")
_REQ_PROF_KEYS = ("address_profile_by_cell", "address_unmatched_residuals", "building_3d_calibration", "poi_brand_chains", "places_quality_calibration")
_REQ_PROF_V3_KEYS = (*_REQ_PROF_KEYS, "poi_brand_catalog_full")
_REQ_MORPH_KEYS = (
    "ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12", "ov_division_lookup",
    "ov_highway_access_targets", "ov_super_magnet_features", "ov_magnet_bosa_stats_res12", "ov_magnet_nuisances_res12",
    "ov_road_canopy_res9",
)
_REQ_ROUTING_KEYS = (
    "ov_origins_res11", "ov_origin_res12_to_res11_map", "targets_0d_overture_res11", "ov_targets_1d_line_res11",
    "ov_targets_2d_single_street", "ov_targets_2d_multi_street", "ov_elected_nms_poles_res11", "overture_n3_cell_masses_res9",
)
_QGIS_WKB_MORPH_KEYS = frozenset({"ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12"})
_SCALAR_V3_KEYS = frozenset({
    "poi_brand_catalog_full", "ov_division_lookup", "ov_highway_access_targets", "ov_super_magnet_features",
    "ov_magnet_bosa_stats_res12", "ov_magnet_nuisances_res12", "ov_road_canopy_res9", "ov_origins_res11",
    "ov_origin_res12_to_res11_map", "targets_0d_overture_res11", "ov_targets_1d_line_res11", "ov_elected_nms_poles_res11",
    "overture_n3_cell_masses_res9",
})
_OPT_WKB_ROUTING_KEYS = frozenset({"ov_targets_2d_single_street", "ov_targets_2d_multi_street"})


def compute_csv_content_sha256(csv_path: Path) -> str:
    """[GLOBAL-ARC-14] [REG-DL-03] Computes deterministic SHA-256 over non-empty, non-'#' UTF-8 CSV lines."""
    if not csv_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing SSOT CSV for hash computation: {csv_path.as_posix()}."
        logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    lines = [ln.strip() for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def compute_overture_v3_hashes(
    release: str, dataset: str, routing_artifacts: Mapping[str, Mapping[str, Any]], config: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    """[GLOBAL-ARC-14] [REG-DL-03] Computes deterministic 16-hex overture_origins_hash and overture_targets_hash."""
    csv_paths: Dict[str, Path] = {}
    for t_name, cfg_keys, def_rel in (
        ("road_csv", ("overture_build_routing_targets.road_magnets_cfg_csv", "build_daas_index_res12.road_magnets_cfg_csv"), "config/csv/road_magnets_cfg.csv"),
        ("brands_csv", ("overture_build_routing_targets.brands_affluence_cfg_csv", "build_daas_index_res12.brands_affluence_cfg_csv"), "config/csv/brands_affluence_cfg.csv"),
    ):
        raw_val = def_rel
        if config is not None:
            for ck in cfg_keys:
                if ck in config and str(config[ck]).strip():
                    raw_val = str(config[ck]).strip().strip('"').strip("'"); break
        p = Path(raw_val)
        if not p.is_file() and not p.is_absolute() and (Path("config/csv") / p.name).is_file():
            p = Path("config/csv") / p.name
        csv_paths[t_name] = p

    road_sha, brands_sha = compute_csv_content_sha256(csv_paths["road_csv"]), compute_csv_content_sha256(csv_paths["brands_csv"])
    shas: Dict[str, str] = {}
    for k in _REQ_ROUTING_KEYS:
        entry = routing_artifacts[k] if k in routing_artifacts else None
        sha = str(entry["sha256"]).strip().lower() if isinstance(entry, Mapping) and "sha256" in entry and entry["sha256"] is not None else ""
        if not sha:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing or empty sha256 for routing artifact '{k}' ({release}/{dataset})."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        shas[k] = sha

    rel_s, ds_s = str(release).strip(), str(dataset).strip()
    orig_doc = {"release": rel_s, "dataset": ds_s, "ov_origins_res11": shas["ov_origins_res11"], "ov_origin_res12_to_res11_map": shas["ov_origin_res12_to_res11_map"], "road_magnets_cfg_sha256": road_sha}
    targ_doc = {
        "release": rel_s, "dataset": ds_s, "targets_0d_overture_res11": shas["targets_0d_overture_res11"],
        "ov_targets_1d_line_res11": shas["ov_targets_1d_line_res11"], "ov_targets_2d_single_street": shas["ov_targets_2d_single_street"],
        "ov_targets_2d_multi_street": shas["ov_targets_2d_multi_street"], "ov_elected_nms_poles_res11": shas["ov_elected_nms_poles_res11"],
        "overture_n3_cell_masses_res9": shas["overture_n3_cell_masses_res9"], "brands_cfg_sha256": brands_sha,
    }
    return {
        "overture_origins_hash": hashlib.sha256(json.dumps(orig_doc, sort_keys=True).encode("utf-8")).hexdigest()[:16],
        "overture_targets_hash": hashlib.sha256(json.dumps(targ_doc, sort_keys=True).encode("utf-8")).hexdigest()[:16],
        "road_magnets_cfg_sha256": road_sha, "brands_cfg_sha256": brands_sha,
    }


def inspect_and_collect_overture_derived(
    dataset_dir: Path, release: str, dataset: str, config: Optional[Mapping[str, Any]] = None, require_v3: bool = False,
    derived_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """[REG-DL-03] [GLOBAL-ARC-14] Validates derived/{divisions,profiles[,morphology,routing]}/ manifests, SHA-256 & WKB guard."""
    eff_root = derived_root if derived_root is not None else (dataset_dir / "derived")
    has_morph = (eff_root / "morphology" / "morphology_manifest.json").is_file()
    has_rout = (eff_root / "routing" / "routing_manifest.json").is_file()
    if has_morph != has_rout or (require_v3 and not (has_morph and has_rout)):
        tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] Partial or missing overture_v3 derived manifests for '{release}/{dataset}' (morphology={has_morph}, routing={has_rout})."
        logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    is_v3 = has_morph and has_rout
    specs: List[Tuple[str, str, str, Sequence[str], bool]] = [
        ("derived_divisions", "divisions", "divisions_manifest.json", _REQ_DIV_KEYS, False),
        ("derived_profiles", "profiles", "profiles_manifest.json", _REQ_PROF_V3_KEYS if is_v3 else _REQ_PROF_KEYS, is_v3),
    ]
    if is_v3:
        specs.extend([("derived_morphology", "morphology", "morphology_manifest.json", _REQ_MORPH_KEYS, True), ("derived_routing", "routing", "routing_manifest.json", _REQ_ROUTING_KEYS, True)])

    sections: Dict[str, Dict[str, Any]] = {}
    for sec_k, sub_d, m_fn, req_keys, check_v3_meta in specs:
        sec_dir, sec_man = eff_root / sub_d, eff_root / sub_d / m_fn
        if not sec_man.is_file():
            tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] Missing {sec_k} manifest: {sec_man.as_posix()}"
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        sdoc = json.loads(sec_man.read_text(encoding="utf-8"))
        arts = sdoc.get("artifacts") if isinstance(sdoc, dict) else None
        if not isinstance(arts, dict) or any(k not in arts or not isinstance(arts[k], dict) for k in req_keys):
            tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] Incomplete {sec_k} artifacts in {sec_man.as_posix()}"
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        check_keys = list(req_keys) + (["poi_brand_catalog_full"] if sec_k == "derived_profiles" and not is_v3 and isinstance(arts.get("poi_brand_catalog_full"), dict) else [])
        for k in check_keys:
            art = arts[k]
            fname, exp_sha = str(art.get("filename") or "").strip(), str(art.get("sha256") or "").strip().lower()
            ap = sec_dir / fname
            if not fname or not ap.is_file() or int(ap.stat().st_size) <= 0:
                tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] Missing/empty {sec_k} Parquet '{k}': {ap.as_posix()}"
                logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            sz = int(ap.stat().st_size)
            with ap.open("rb") as fh:
                act_sha = hashlib.file_digest(fh, "sha256").hexdigest().lower()
            if not exp_sha or act_sha != exp_sha:
                tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] SHA-256 mismatch on {ap.as_posix()} (expected={exp_sha}, actual={act_sha})."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
            if check_v3_meta:
                if "size_bytes" in art and int(art["size_bytes"]) != sz:
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Size mismatch on {ap.name}: disk={sz} != manifest={art['size_bytes']}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
                try: meta, schema = pq.read_metadata(ap.as_posix()), pq.read_schema(ap.as_posix())
                except (OSError, pa.ArrowException, ValueError) as exc:
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted V3 Parquet {ap.as_posix()}: {exc}"
                    logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
                codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
                codec = "NONE" if codec == "UNCOMPRESSED" else codec
                if codec not in _ACCEPTED_DERIVED_CODECS or ("row_count" in art and int(art["row_count"]) != int(meta.num_rows)):
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid V3 metadata on {ap.name}: codec={codec}, rows={meta.num_rows}, manifest_rows={art.get('row_count')}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
                cols, has_geo = list(schema.names), bool(schema.metadata and b"geo" in schema.metadata)
                if k in _QGIS_WKB_MORPH_KEYS:
                    if "geometry" not in cols or (int(meta.num_rows) > 0 and not has_geo):
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing QGIS WKB geometry or 'geo' metadata on {ap.name}."
                        logger.error(tagged_msg); raise ValueError(tagged_msg)
                    if int(meta.num_rows) > 0:
                        g_idx = next(i for i in range(int(meta.num_columns)) if meta.schema.column(i).name == "geometry")
                        if any(meta.row_group(r).column(g_idx).is_stats_set and int(meta.row_group(r).column(g_idx).statistics.null_count) > 0 for r in range(int(meta.num_row_groups))):
                            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] NULL geometry detected in QGIS WKB layer {ap.name}."
                            logger.error(tagged_msg); raise ValueError(tagged_msg)
                elif k in _SCALAR_V3_KEYS:
                    forb = [c for c in cols if c.lower() in ("geometry", "geom", "bbox") or c.lower().startswith("wkb")]
                    if forb or has_geo:
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Forbidden WKB/geo leak on scalar V3 table {ap.name}: cols={forb}, geo={has_geo}."
                        logger.error(tagged_msg); raise ValueError(tagged_msg)
                elif k in _OPT_WKB_ROUTING_KEYS and "geometry" in cols and int(meta.num_rows) > 0:
                    g_idx = next(i for i in range(int(meta.num_columns)) if meta.schema.column(i).name == "geometry")
                    if any(meta.row_group(r).column(g_idx).is_stats_set and int(meta.row_group(r).column(g_idx).statistics.null_count) > 0 for r in range(int(meta.num_row_groups))):
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] NULL geometry detected in OPT_WKB layer {ap.name}."
                        logger.error(tagged_msg); raise ValueError(tagged_msg)
        derived_csvs = sdoc.get("derived_csvs") if sec_k == "derived_profiles" and isinstance(sdoc.get("derived_csvs"), dict) else None
        if derived_csvs:
            for ck, ce in derived_csvs.items():
                cfn = str(ce.get("filename") or "").strip() if isinstance(ce, dict) else ""
                cp, csha = sec_dir / cfn, (str(ce.get("sha256") or "").strip().lower() if isinstance(ce, dict) else "")
                if not cfn or not cp.is_file():
                    tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] Missing derived profile CSV '{ck}': {cp.as_posix()}"
                    logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
                with cp.open("rb") as fh:
                    act_csha = hashlib.file_digest(fh, "sha256").hexdigest().lower()
                if csha and act_csha != csha:
                    tagged_msg = f"[REG-DL-03] [GLOBAL-ARC-14] SHA-256 mismatch on derived CSV {cp.name}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
        with sec_man.open("rb") as fh:
            man_sha = hashlib.file_digest(fh, "sha256").hexdigest()
        sec_payload: Dict[str, Any] = {"manifest": sec_man.as_posix(), "manifest_sha256": man_sha, "artifacts": {k: arts[k] for k in check_keys}}
        if derived_csvs is not None:
            sec_payload["derived_csvs"] = derived_csvs
        sections[sec_k] = sec_payload
    if is_v3:
        return {"schema_version": "overture_v3", "sections": sections, **compute_overture_v3_hashes(release, dataset, sections["derived_routing"]["artifacts"], config=config)}
    return {"schema_version": "overture_v2", "sections": sections}


def verify_overture_v3_preflight_artifacts(
    dataset_dir: Path, release: str, dataset: str, ds_entry: Optional[Mapping[str, Any]], ds_doc: Mapping[str, Any],
    config: Optional[Mapping[str, Any]] = None, require_v3: bool = False, derived_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-DL-03] 100% O(1) pre-flight guard for overture_v3 derived/{profiles(v3),morphology,routing}/, WKB & hashes."""
    has_capsule = isinstance(ds_entry, Mapping) and bool(str(ds_entry.get("derived_run_id") or "").strip())
    eff_sv = str(ds_entry.get("schema_version") or "") if (has_capsule and ds_entry is not None) else str(ds_doc.get("schema_version") or "")
    if eff_sv != "overture_v3":
        if require_v3:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Strict overture_v3 required for '{release}/{dataset}', found {eff_sv!r}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        return {"v3_verified": False, "derived_profiles_v3_checked": 0, "derived_morphology_checked": 0, "derived_routing_checked": 0, "overture_origins_hash": None, "overture_targets_hash": None}

    eff_root = derived_root if derived_root is not None else (resolve_overture_derived_root(config, release=release, dataset=dataset, ds_entry=ds_entry) if config is not None else (dataset_dir / "derived"))
    routing_arts: Dict[str, Any] = {}
    for sec_k, sub_d, m_fn, req_keys in (
        ("derived_profiles", "profiles", "profiles_manifest.json", ("poi_brand_catalog_full",)),
        ("derived_morphology", "morphology", "morphology_manifest.json", _REQ_MORPH_KEYS),
        ("derived_routing", "routing", "routing_manifest.json", _REQ_ROUTING_KEYS),
    ):
        ent_sec = ds_entry.get(sec_k) if ds_entry is not None else None
        ds_sec = ds_doc.get(sec_k)
        if has_capsule:
            if not isinstance(ent_sec, dict):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing '{sec_k}' section in capsule overture_v3 manifest for '{release}/{dataset}'."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
            exp_m_sha = str(ent_sec.get("manifest_sha256") or "").strip().lower()
        else:
            if not isinstance(ds_sec, dict) or (ds_entry is not None and not isinstance(ent_sec, dict)):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing '{sec_k}' section in overture_v3 manifest for '{release}/{dataset}'."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
            exp_m_sha = str((ent_sec.get("manifest_sha256") if isinstance(ent_sec, dict) else None) or ds_sec.get("manifest_sha256") or "").strip().lower()
        m_path = eff_root / sub_d / m_fn
        if not m_path.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing V3 derived manifest at {m_path.as_posix()}."
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        with m_path.open("rb") as fh:
            act_m_sha = hashlib.file_digest(fh, "sha256").hexdigest().lower()
        if not exp_m_sha or act_m_sha != exp_m_sha:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] manifest_sha256 mismatch on {m_path.name}: disk={act_m_sha} != manifest={exp_m_sha}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        try: m_doc = json.loads(m_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in V3 manifest {m_path.as_posix()}: {exc}"
            logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
        arts = m_doc.get("artifacts") if isinstance(m_doc, dict) else None
        if not isinstance(arts, dict) or any(not isinstance(arts.get(k), dict) for k in req_keys):
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Incomplete V3 derived manifest {m_path.name}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        for k in req_keys:
            art = arts[k]
            fname = str(art.get("filename") or "").strip()
            pq_p = eff_root / sub_d / fname if fname else eff_root / sub_d / f"{k}.parquet"
            if not fname or not pq_p.is_file():
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing V3 Parquet artifact '{k}' at {pq_p.as_posix()}."
                logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            sz = int(pq_p.stat().st_size)
            if sz <= 0 or ("size_bytes" in art and int(art["size_bytes"]) != sz):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid or mismatched size on {pq_p.name}: disk={sz}, manifest={art.get('size_bytes')}."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
            try: meta, schema = pq.read_metadata(pq_p.as_posix()), pq.read_schema(pq_p.as_posix())
            except (OSError, pa.ArrowException, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted V3 Parquet at {pq_p.as_posix()}: {exc}"
                logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
            codec = "NONE" if codec == "UNCOMPRESSED" else codec
            if codec not in _ACCEPTED_DERIVED_CODECS or ("row_count" in art and int(art["row_count"]) != int(meta.num_rows)):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid V3 Parquet metadata on {pq_p.name}: codec={codec}, rows={meta.num_rows}, manifest_rows={art.get('row_count')}."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
            cols, has_geo = list(schema.names), bool(schema.metadata and b"geo" in schema.metadata)
            if k in _QGIS_WKB_MORPH_KEYS:
                if "geometry" not in cols or (int(meta.num_rows) > 0 and not has_geo):
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] QGIS WKB guard failed on {pq_p.name}: geometry_col={'geometry' in cols}, geo_kv={has_geo}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
                if int(meta.num_rows) > 0:
                    g_idx = next(i for i in range(int(meta.num_columns)) if meta.schema.column(i).name == "geometry")
                    if any(meta.row_group(r).column(g_idx).is_stats_set and int(meta.row_group(r).column(g_idx).statistics.null_count) > 0 for r in range(int(meta.num_row_groups))):
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] QGIS WKB NULL geometry detected on {pq_p.name}."
                        logger.error(tagged_msg); raise ValueError(tagged_msg)
            elif k in _SCALAR_V3_KEYS:
                forb = [c for c in cols if c.lower() in ("geometry", "geom", "bbox") or c.lower().startswith("wkb")]
                if forb or has_geo:
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Scalar WKB guard failed on {pq_p.name}: forb={forb}, geo_kv={has_geo}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
            elif k in _OPT_WKB_ROUTING_KEYS and "geometry" in cols and int(meta.num_rows) > 0:
                g_idx = next(i for i in range(int(meta.num_columns)) if meta.schema.column(i).name == "geometry")
                if any(meta.row_group(r).column(g_idx).is_stats_set and int(meta.row_group(r).column(g_idx).statistics.null_count) > 0 for r in range(int(meta.num_row_groups))):
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] OPT_WKB NULL geometry detected on {pq_p.name}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
        if sec_k == "derived_routing":
            routing_arts = arts

    live_hashes = compute_overture_v3_hashes(release, dataset, routing_arts, config=config)
    hash_sources: List[Tuple[str, Mapping[str, Any]]] = [("overture_manifest.json", ds_entry)] if has_capsule and ds_entry is not None else [("dataset_manifest.json", ds_doc), *([("overture_manifest.json", ds_entry)] if ds_entry is not None else [])]
    for hk in ("overture_origins_hash", "overture_targets_hash"):
        expected = live_hashes[hk]
        for label, src in hash_sources:
            val = str(src.get(hk) or "").strip().lower()
            if not val or val != expected:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] {hk} drift in {label} for '{release}/{dataset}': manifest={val!r} != live={expected!r}."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
    return {
        "v3_verified": True, "derived_profiles_v3_checked": 1, "derived_morphology_checked": len(_REQ_MORPH_KEYS), "derived_routing_checked": len(_REQ_ROUTING_KEYS),
        "overture_origins_hash": live_hashes["overture_origins_hash"], "overture_targets_hash": live_hashes["overture_targets_hash"],
    }
