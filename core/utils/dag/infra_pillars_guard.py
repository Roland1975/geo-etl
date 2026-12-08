# core/utils/dag/infra_pillars_guard.py

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.overture_v3_guard import compute_csv_content_sha256
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6, parse_pinned_res6_scope
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths

logger = logging.getLogger(__name__)
_STAGE50_ID = "infra_build_routing_pillars"
_STAGE50_CSV_KEYS = (
    f"{_STAGE50_ID}.routing_tuples_cfg_csv",
    f"{_STAGE50_ID}.pyramid_strata_nms_cfg_csv",
    f"{_STAGE50_ID}.road_magnets_cfg_csv",
    f"{_STAGE50_ID}.facade_snapping_cfg_csv",
)
_HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
_V3_PARTITION_DIR_KEYS: Dict[str, str] = {
    "edges_res11_cache": "edges_res11_dir",
    "macro_edges_res9_cache": "macro_edges_res9_dir",
    "transit_probes_res9_cache": "transit_probes_res9_dir",
    "shared_isochrones": "shared_isochrones_dir",
    "transit_isochrones": "transit_isochrones_dir",
}
_V3_SINGLE_PATH_KEYS: Dict[str, str] = {
    "targets_0d_transit_res11": "targets_0d_transit_path",
    "elected_nms_poles_infra_res11": "elected_nms_poles_infra_path",
}


def compute_infra_routing_cfg_hash(config: Mapping[str, Any]) -> str:
    """[GLOBAL-ARC-14] [REG-VAL-11] Computes deterministic 16-hex Stage 50 routing_cfg_hash (parity with InfraPillarsRoutingMixin)."""
    csv_shas: Dict[str, str] = {}
    for ck in _STAGE50_CSV_KEYS:
        p = Path(str(config[ck]).strip().strip('"').strip("'"))
        if not p.is_file() and (Path("config/csv") / p.name).is_file():
            p = Path("config/csv") / p.name
        csv_shas[ck] = compute_csv_content_sha256(p)
    rare_radii = [float(x) for x in config[f"{_STAGE50_ID}.macro_rare_radii_m"]]
    if len(rare_radii) != 3 or any(r <= 0 for r in rare_radii):
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] macro_rare_radii_m must have 3 positive radii, got {rare_radii}."
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    rcfg_payload: Dict[str, Any] = {
        "csv_shas": csv_shas,
        "macro_rare_radii_m": rare_radii,
        "sparse_halo_ring_k": int(config[f"{_STAGE50_ID}.sparse_halo_ring_k"]),
        "macro_dense_halo_ring_k": int(config[f"{_STAGE50_ID}.macro_dense_halo_ring_k"]),
        "macro_dense_fallback_ring_k": int(config[f"{_STAGE50_ID}.macro_dense_fallback_ring_k"]),
        "max_walk_euclid_m": float(config[f"{_STAGE50_ID}.max_walk_euclid_m"]),
        "max_bike_euclid_m": float(config[f"{_STAGE50_ID}.max_bike_euclid_m"]),
        "max_auto_euclid_m": float(config[f"{_STAGE50_ID}.max_auto_euclid_m"]),
        "block_res8_radius_pad_m": float(config[f"{_STAGE50_ID}.block_res8_radius_pad_m"]),
        "valhalla_fetch_margin_cap": int(config[f"{_STAGE50_ID}.valhalla_fetch_margin_cap"]),
        "valhalla_iso_covered_margin_cap": int(config[f"{_STAGE50_ID}.valhalla_iso_covered_margin_cap"]),
        "isochrone_prefilter_ring_k": int(config[f"{_STAGE50_ID}.isochrone_prefilter_ring_k"]),
    }
    return hashlib.sha256(json.dumps(rcfg_payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def resolve_infra_v3_table_expr(
    config: Mapping[str, Any], table_kind: str, required_tiles: Optional[Sequence[str]] = None,
) -> Tuple[Optional[str], List[Path]]:
    """[GLOBAL-ARC-14] [REG-VAL-11] Resolves DuckDB read_parquet(..., hive_partitioning=false) expr for an INFRA v3 table."""
    norm_kind = str(table_kind).strip()
    if norm_kind not in _V3_PARTITION_DIR_KEYS and norm_kind not in _V3_SINGLE_PATH_KEYS:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Unknown INFRA v3 table_kind: {table_kind!r}."
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    cfg_dict = dict(config)
    v3_paths = resolve_valhalla_v3_cache_paths(cfg_dict)
    if norm_kind in _V3_SINGLE_PATH_KEYS:
        art_p = Path(v3_paths[_V3_SINGLE_PATH_KEYS[norm_kind]])
        if not art_p.is_file():
            return None, []
        esc = art_p.as_posix().replace("'", "''")
        return f"read_parquet('{esc}', hive_partitioning=false)", [art_p]
    target_dir = Path(v3_paths[_V3_PARTITION_DIR_KEYS[norm_kind]])
    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'") if "global.active_toi" in config else ""
    req_tiles: Optional[List[str]]
    if required_tiles is not None:
        req_tiles = [str(t).strip().lower() for t in required_tiles if str(t).strip()]
    elif active_toi and f"global.toi_{active_toi}" in config:
        req_tiles = compute_toi_required_h3_res6(cfg_dict, toi_slug=active_toi)
    else:
        req_tiles = None
    pin_scope = parse_pinned_res6_scope(config["global.pinned_res6_scope"]) if "global.pinned_res6_scope" in config else []
    return resolve_partition_parquet_expr(target_dir, required_tiles=req_tiles, pinned_scope=pin_scope or None)


def resolve_overture_v3_routing_path(
    config: Mapping[str, Any], artifact_filename: str, subdir: str = "routing"
) -> Optional[Path]:
    """[GLOBAL-ARC-14] [REG-DL-03] Resolves an OVERTURE v3 derived/<subdir>/<artifact_filename> Parquet path if present."""
    fname = str(artifact_filename).strip()
    sub = str(subdir).strip().strip("/")
    if not fname or not sub:
        return None
    ov_base = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
    resolved_rel = resolve_active_overture_release(config)
    ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in config else "ingest_overture_transit.overture_source_dataset"
    dataset = str(config[ds_k]).strip().strip('"').strip("'")
    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
    if not (ov_base / resolved_rel / dataset).is_dir() and (ov_base / resolved_rel / active_toi).is_dir():
        dataset = active_toi
    cand = ov_base / resolved_rel / dataset / "derived" / sub / fname
    return cand if cand.is_file() else None


def verify_infra_v3_pillars_preflight(
    config: Mapping[str, Any], manifest: Mapping[str, Any], active_stages: Sequence[str], require_v3: bool = False,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-VAL-11] [REG-VAL-12] O(1) Fail-Fast guard for INFRA v3 5-table & infra_targets Complete=N/N & hashes."""
    if str(manifest.get("v3_cache_layout") or "").strip() != "h3_res6_v3":
        if require_v3:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Strict INFRA h3_res6_v3 layout required, got v3_cache_layout={manifest.get('v3_cache_layout')!r}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        return {
            "v3_pillars_verified": False, "osm_graph_hash": None, "overture_origins_hash": None,
            "overture_targets_hash": None, "routing_cfg_hash": None, "required_tiles": 0, "tables_checked": [], "infra_targets_checked": 0,
        }

    cfg_dict = dict(config)
    v3_paths = resolve_valhalla_v3_cache_paths(cfg_dict)
    live_osm, live_tiles = str(v3_paths["osm_graph_hash"]), str(v3_paths["tiles_hash"])
    live_bundle, live_profile = str(v3_paths["gtfs_bundle_hash"]), str(v3_paths["profile_id"])
    if str(manifest.get("osm_graph_hash") or "").strip() != live_osm:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] INFRA v3 osm_graph_hash drift: manifest={manifest.get('osm_graph_hash')!r} != live={live_osm!r}."
        logger.error(tagged_msg); raise ValueError(tagged_msg)

    docs: Dict[str, Dict[str, Any]] = {}
    for label, mp in (("cache_manifest.json", Path(v3_paths["manifest_path"])), ("profile_cache_manifest.json", Path(v3_paths["profile_manifest_path"]))):
        if not mp.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing INFRA v3 {label} at {mp.as_posix()}; run 'make infra'."
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        try:
            loaded = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid JSON in INFRA v3 {label} {mp.as_posix()}: {exc}"
            logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
        if not isinstance(loaded, dict):
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Malformed INFRA v3 {label} at {mp.as_posix()}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        docs[label] = loaded

    cm_doc, pm_doc = docs["cache_manifest.json"], docs["profile_cache_manifest.json"]
    cm_exp = (("schema_version", "infra_v3"), ("cache_layout", "h3_res6_v3"), ("osm_graph_hash", live_osm), ("tiles_hash", live_tiles), ("gtfs_bundle_hash", live_bundle))
    pm_exp = (*cm_exp, ("profile_id", live_profile))
    for label, doc, exp_pairs in (("cache_manifest.json", cm_doc, cm_exp), ("profile_cache_manifest.json", pm_doc, pm_exp)):
        bad = [f"{k}={doc.get(k)!r}!=expected({v!r})" for k, v in exp_pairs if str(doc.get(k) or "").strip() != v]
        if bad:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] INFRA v3 {label} drift ({', '.join(bad)}); run 'make infra'."
            logger.error(tagged_msg); raise ValueError(tagged_msg)

    live_rcfg = compute_infra_routing_cfg_hash(config)
    for label, m_doc in (("infra_manifest.json", manifest), ("cache_manifest.json", cm_doc), ("profile_cache_manifest.json", pm_doc)):
        rcfg_val = str(m_doc.get("routing_cfg_hash") or "").strip().lower()
        if rcfg_val != live_rcfg:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] INFRA v3 routing_cfg_hash drift in {label}: {rcfg_val!r} != live={live_rcfg!r}; run 'make infra'."
            logger.error(tagged_msg); raise ValueError(tagged_msg)

    man_orig = str(manifest.get("overture_origins_hash") or "").strip().lower()
    man_tgt = str(manifest.get("overture_targets_hash") or "").strip().lower()
    for hk, expected in (("overture_origins_hash", man_orig), ("overture_targets_hash", man_tgt)):
        if not _HEX16_RE.match(expected):
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid or missing 16-hex {hk}={expected!r} in infra_manifest.json; run 'make infra'."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        for label, doc in (("cache_manifest.json", cm_doc), ("profile_cache_manifest.json", pm_doc)):
            val = str(doc.get(hk) or "").strip().lower()
            if val != expected:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] INFRA v3 {hk} drift in {label}: {val!r} != infra_manifest={expected!r}; run 'make infra'."
                logger.error(tagged_msg); raise ValueError(tagged_msg)

    active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
    ov_base = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
    ov_ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in config else "ingest_overture_transit.overture_source_dataset"
    ov_rel_k = "global.overture_release" if "global.overture_release" in config else "ingest_overture_transit.overture_release"
    ov_ds = str(config[ov_ds_k]).strip().strip('"').strip("'")
    raw_rel = str(config[ov_rel_k]).strip().strip('"').strip("'")
    ov_man_p = Path(str(config["global.overture_manifest_path"]).strip().strip('"').strip("'"))
    ov_rel = raw_rel if raw_rel.lower() != "active" else (resolve_active_overture_release(config) if (ov_man_p.is_file() or (ov_base / "active").is_symlink()) else "")
    if ov_rel:
        if not (ov_base / ov_rel / ov_ds).is_dir() and (ov_base / ov_rel / active_toi).is_dir():
            ov_ds = active_toi
        ov_ds_man = ov_base / ov_rel / ov_ds / "dataset_manifest.json"
        if ov_ds_man.is_file():
            try:
                ov_doc = json.loads(ov_ds_man.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid Overture dataset_manifest.json {ov_ds_man.as_posix()}: {exc}"
                logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            if isinstance(ov_doc, dict):
                for hk, exp_h in (("overture_origins_hash", man_orig), ("overture_targets_hash", man_tgt)):
                    live_ov_h = str(ov_doc.get(hk) or "").strip().lower()
                    if live_ov_h and live_ov_h != exp_h:
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Overture v3 live {hk} drift ({ov_rel}/{ov_ds}): live={live_ov_h!r} != infra={exp_h!r}; run 'make infra'."
                        logger.error(tagged_msg); raise ValueError(tagged_msg)

    req_tiles = compute_toi_required_h3_res6(cfg_dict, toi_slug=active_toi)
    pin_scope = parse_pinned_res6_scope(config["global.pinned_res6_scope"]) if "global.pinned_res6_scope" in config else []
    if pin_scope:
        pin_set = set(pin_scope)
        req_tiles = [t for t in req_tiles if t in pin_set]
    if not req_tiles:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Empty required H3 Res 6 tile set for TOI '{active_toi}' (pinned_res6_scope={pin_scope})."
        logger.error(tagged_msg); raise ValueError(tagged_msg)

    cm_tables: Dict[str, Any] = cm_doc["tables"] if ("tables" in cm_doc and isinstance(cm_doc["tables"], dict)) else {}
    pm_tables: Dict[str, Any] = pm_doc["tables"] if ("tables" in pm_doc and isinstance(pm_doc["tables"], dict)) else {}
    remedy = f'make infra-activate stages="40-55" toi={active_toi} && make infra'
    table_specs: Tuple[Tuple[str, Path, Mapping[str, Any], bool], ...] = (
        ("edges_res11_cache", Path(v3_paths["edges_res11_dir"]), cm_tables, True),
        ("macro_edges_res9_cache", Path(v3_paths["macro_edges_res9_dir"]), cm_tables, True),
        ("transit_probes_res9_cache", Path(v3_paths["transit_probes_res9_dir"]), pm_tables, True),
        ("shared_isochrones", Path(v3_paths["shared_isochrones_dir"]), cm_tables, False),
        ("transit_isochrones", Path(v3_paths["transit_isochrones_dir"]), pm_tables, False),
    )
    tile_expected_hashes = (("overture_origins_hash", man_orig), ("overture_targets_hash", man_tgt), ("routing_cfg_hash", live_rcfg))
    for tbl_name, tbl_dir, man_tables, strict_tile_hashes in table_specs:
        disk_parts = list_h3_res6_partitions(tbl_dir)
        tbl_entry = man_tables.get(tbl_name) if isinstance(man_tables, Mapping) else None
        tiles_meta = tbl_entry.get("tiles") if isinstance(tbl_entry, Mapping) else None
        if not isinstance(tiles_meta, Mapping):
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing manifest tiles index for INFRA v3 table '{tbl_name}'; run '{remedy}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        for tile_hex in req_tiles:
            tile_p = disk_parts.get(tile_hex)
            if tile_p is None or not tile_p.is_file():
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing INFRA v3 partition {tbl_name}/{tile_hex} for TOI '{active_toi}'; run '{remedy}'."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            t_meta = tiles_meta.get(tile_hex)
            t_status = str(t_meta.get("status") or "").strip() if isinstance(t_meta, Mapping) else ""
            if not isinstance(t_meta, Mapping) or t_status != "complete":
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Incomplete INFRA v3 tile {tbl_name}/{tile_hex} (status={t_status!r}); run '{remedy}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if strict_tile_hashes:
                for hk, exp_h in tile_expected_hashes:
                    th_val = str(t_meta.get(hk) or "").strip().lower()
                    if th_val != exp_h:
                        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] INFRA v3 tile {tbl_name}/{tile_hex} {hk} drift: {th_val!r} != {exp_h!r}; run '{remedy}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            try: meta = pq.read_metadata(tile_p.as_posix())
            except (OSError, pa.ArrowException, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Corrupted INFRA v3 partition {tile_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            nrows, ncols, nrgs = int(meta.num_rows), int(meta.num_columns), int(meta.num_row_groups)
            if ncols <= 0:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid 0-column INFRA v3 partition {tile_p.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if nrows == 0:
                if not (bool(t_meta.get("sentinel")) or ("rows" in t_meta and int(t_meta["rows"]) == 0)):
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Undeclared 0-row INFRA v3 partition {tile_p.as_posix()} (not marked sentinel)."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            else:
                codec = str(meta.row_group(0).column(0).compression).upper() if nrgs > 0 else "UNKNOWN"
                if codec != "ZSTD":
                    tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-VAL-11] Non-ZSTD INFRA v3 partition {tile_p.as_posix()} (compression={codec})."; logger.error(tagged_msg); raise ValueError(tagged_msg)

    it_meta = pm_tables.get("infra_targets") if isinstance(pm_tables, Mapping) else None
    infra_targets_checked = 0
    if isinstance(it_meta, Mapping):
        for tgt_k, path_k in _V3_SINGLE_PATH_KEYS.items():
            ent = it_meta.get(tgt_k)
            if not isinstance(ent, Mapping):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing INFRA v3 infra_targets entry '{tgt_k}' in profile_cache_manifest.json; run '{remedy}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            fn = str(ent.get("filename") or "").strip()
            tgt_p = (Path(v3_paths["infra_targets_dir"]) / fn) if fn else Path(v3_paths[path_k])
            if not tgt_p.is_file():
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Missing INFRA v3 infra_target '{tgt_k}' at {tgt_p.as_posix()}; run '{remedy}'."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            sz = int(tgt_p.stat().st_size)
            if sz <= 0 or ("size_bytes" in ent and int(ent["size_bytes"]) != sz):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid or mismatched size on INFRA v3 infra_target {tgt_p.name}: disk={sz}, manifest={ent.get('size_bytes')}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            try: meta = pq.read_metadata(tgt_p.as_posix())
            except (OSError, pa.ArrowException, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Corrupted INFRA v3 infra_target {tgt_p.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            t_rows, t_cols, t_rgs = int(meta.num_rows), int(meta.num_columns), int(meta.num_row_groups)
            if t_cols <= 0 or ("rows" in ent and int(ent["rows"]) != t_rows):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid schema or row count on INFRA v3 infra_target {tgt_p.name}: cols={t_cols}, rows={t_rows}, manifest={ent.get('rows')}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if t_rows > 0 and (str(meta.row_group(0).column(0).compression).upper() if t_rgs > 0 else "UNKNOWN") != "ZSTD":
                tagged_msg = f"[GLOBAL-ARC-14] [GLOBAL-ARC-43] [REG-VAL-11] Non-ZSTD INFRA v3 infra_target {tgt_p.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            infra_targets_checked += 1

    logger.info(
        f"[GLOBAL-ARC-14] [REG-VAL-11] [REG-VAL-12] INFRA v3 pillars pre-flight verified O(1) "
        f"(Complete={len(req_tiles)}/{len(req_tiles)} across 5 tables, infra_targets={infra_targets_checked}, osm={live_osm}, orig={man_orig}, tgt={man_tgt}, rcfg={live_rcfg}, stages={len(active_stages)})."
    )
    return {
        "v3_pillars_verified": True, "osm_graph_hash": live_osm, "overture_origins_hash": man_orig,
        "overture_targets_hash": man_tgt, "routing_cfg_hash": live_rcfg, "required_tiles": len(req_tiles),
        "tables_checked": [t[0] for t in table_specs], "infra_targets_checked": infra_targets_checked,
    }
