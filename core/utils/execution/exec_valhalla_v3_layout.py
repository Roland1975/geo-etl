# core/utils/execution/exec_valhalla_v3_layout.py

import csv
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from core.utils.config.ssot_footprint_resolver import resolve_osm_bundle_pbfs
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
from core.utils.execution.exec_valhalla_manifest_refs import resolve_valhalla_cache_dir_names

logger = logging.getLogger(__name__)
_H3_RES6_HEX_RE = re.compile(r"^[0-9a-f]{15}$")
_SHORT_HASH_RE = re.compile(r"^[0-9a-f]{8,}$")
_V3_VALID_TABLE_KINDS = frozenset({"isochrones_shared", "isochrones_transit", "edges_res11", "macro_edges_res9", "transit_probes_res9"})
_V3_SHARED_TABLES = frozenset({"shared_isochrones", "edges_res11_cache", "macro_edges_res9_cache"})
_V3_PROFILE_TABLES = frozenset({"transit_isochrones", "transit_probes_res9_cache", "infra_targets"})


def compute_osm_graph_fingerprint(config: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """[REG-VAL-11] & [GLOBAL-ARC-25] Computes deterministic GTFS-independent h3_res6_v3 osm_graph_hash."""
    schema_version = str(config["global.valhalla_cache_schema_version"]).strip().strip('"').strip("'")
    sample_bytes = int(config["global.valhalla_cache_fingerprint_sample_bytes"])
    hex_len = int(config["global.valhalla_cache_fingerprint_hex_len"])
    osm_release = str(config["global.osm_release"]).strip().strip('"').strip("'")
    _, bundle_rows, pbf_paths = resolve_osm_bundle_pbfs(config)

    osm_field_key = "osm_pbf"
    osm_field_val: Any = None
    if len(bundle_rows) <= 1:
        osm_pbf_path = pbf_paths[0]
        if osm_pbf_path.is_file():
            st, h_pbf = osm_pbf_path.stat(), hashlib.sha256()
            with osm_pbf_path.open("rb") as f:
                head = f.read(sample_bytes)
                h_pbf.update(head)
                f.seek(max(0, st.st_size - sample_bytes)) if st.st_size > sample_bytes else None
                h_pbf.update(f.read(sample_bytes) if st.st_size > sample_bytes else head)
            osm_field_val = {"release": osm_release, "size": int(st.st_size), "sample_sha256": h_pbf.hexdigest()}
        else:
            osm_field_val = {"release": osm_release, "status": "missing"}
    else:
        osm_field_key = "osm_pbfs"
        pbfs_meta: List[Dict[str, Any]] = []
        for br, src_pbf in zip(bundle_rows, pbf_paths):
            entry: Dict[str, Any] = {
                "osm_source_id": br["osm_source_id"].strip(), "country_iso2": br["country_iso2"].strip(),
                "pbf_filename": br["pbf_filename"].strip(), "merge_order": int(br["merge_order"].strip()), "release": osm_release,
            }
            if src_pbf.is_file():
                st, h_pbf = src_pbf.stat(), hashlib.sha256()
                with src_pbf.open("rb") as f:
                    head = f.read(sample_bytes)
                    h_pbf.update(head)
                    f.seek(max(0, st.st_size - sample_bytes)) if st.st_size > sample_bytes else None
                    h_pbf.update(f.read(sample_bytes) if st.st_size > sample_bytes else head)
                entry["size"], entry["sample_sha256"] = int(st.st_size), h_pbf.hexdigest()
            else:
                entry["status"] = "missing"
            pbfs_meta.append(entry)
        osm_field_val = pbfs_meta

    val_prof_p = Path(str(config["global.valhalla_routing_profiles_cfg_csv"]).strip().strip('"').strip("'"))
    val_shared_sha = "missing"
    if val_prof_p.is_file():
        v_lines = [ln for ln in val_prof_p.read_text(encoding="utf-8").splitlines(keepends=True) if ln.strip() and not ln.lstrip().startswith("#")]
        v_hdr = next(csv.reader([v_lines[0]])) if v_lines else []
        en_i = v_hdr.index("enabled") if "enabled" in v_hdr else -1
        if v_lines and "cache_scope" in v_hdr:
            sc_i = v_hdr.index("cache_scope")
            kept = [v_lines[0]] + [
                ln for ln in v_lines[1:]
                if len(rc := next(csv.reader([ln]))) > sc_i and rc[sc_i].strip().lower() == "shared"
                and (en_i < 0 or (len(rc) > en_i and rc[en_i].strip().lower() == "true"))
            ]
        elif v_lines and "date_time_type" in v_hdr:
            dt_i = v_hdr.index("date_time_type")
            kept = [v_lines[0]] + [
                ln for ln in v_lines[1:]
                if len(rc := next(csv.reader([ln]))) > dt_i and rc[dt_i].strip() == "0"
                and (en_i < 0 or (len(rc) > en_i and rc[en_i].strip().lower() == "true"))
            ]
        else:
            kept = v_lines
        val_shared_sha = hashlib.sha256("".join(kept).encode("utf-8")).hexdigest()

    osm_manifest: Dict[str, Any] = {
        "hash_algorithm_version": "h3_res6_v3",
        "schema_version": schema_version,
        osm_field_key: osm_field_val,
        "valhalla_build_contract": {
            "valhalla_shared_profiles_sha256": val_shared_sha,
            "valhalla_workarounds": ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"],
            "mjolnir_max_cache_size": int(config["infra_build_valhalla_graph.mjolnir_max_cache_size"]),
        },
    }
    payload = json.dumps(osm_manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:hex_len], osm_manifest


def resolve_valhalla_v3_cache_paths(config: Dict[str, Any]) -> Dict[str, Any]:
    """[REG-VAL-11] Resolves the h3_res6_v3 decoupled OSM shared & GTFS profile cache layout."""
    active_profile = resolve_active_gtfs_profile(config)
    profile_id, osm_bundle_id = str(active_profile["profile_id"]), str(active_profile["osm_bundle_id"])
    osm_graph_hash, osm_manifest = compute_osm_graph_fingerprint(config)
    tiles_hash, manifest = compute_valhalla_graph_fingerprint(config)
    gtfs_bundle_hash = str(manifest["gtfs_bundle_hash"])
    root_dir = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
    cache_dir_name, profile_dir_name = resolve_valhalla_cache_dir_names(osm_bundle_id, osm_graph_hash, profile_id, gtfs_bundle_hash)
    cache_dir = root_dir / cache_dir_name
    shared_routing_dir = cache_dir / "shared_routing"
    profile_cache_dir = cache_dir / "profiles" / profile_dir_name
    infra_targets_dir = profile_cache_dir / "infra_targets"
    return {
        "cache_layout": "h3_res6_v3", "schema_version": "infra_v3",
        "osm_bundle_id": osm_bundle_id, "osm_graph_hash": osm_graph_hash,
        "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": gtfs_bundle_hash,
        "profile_id": profile_id,
        "transit_reference_date": str(active_profile["transit_reference_date"]),
        "transit_reference_time": str(active_profile["transit_reference_time"]),
        "osm_manifest": osm_manifest, "manifest": manifest,
        "cache_dir": cache_dir, "manifest_path": cache_dir / "cache_manifest.json",
        "shared_isochrones_dir": cache_dir / "shared_isochrones", "shared_routing_dir": shared_routing_dir,
        "edges_res11_dir": shared_routing_dir / "edges_res11_cache",
        "macro_edges_res9_dir": shared_routing_dir / "macro_edges_res9_cache",
        "profile_cache_dir": profile_cache_dir, "profile_manifest_path": profile_cache_dir / "profile_cache_manifest.json",
        "transit_isochrones_dir": profile_cache_dir / "transit_isochrones",
        "transit_probes_res9_dir": profile_cache_dir / "transit_probes_res9_cache",
        "infra_targets_dir": infra_targets_dir,
        "targets_0d_transit_path": infra_targets_dir / "targets_0d_transit_res11.parquet",
        "elected_nms_poles_infra_path": infra_targets_dir / "elected_nms_poles_infra_res11.parquet",
    }


def format_h3_res6_v3_partition_filename(tile_hex: str, table_kind: str, short_hash: str) -> str:
    """[REG-VAL-11] Formats a self-describing h3_res6_v3 partition filename (<h3_res6>__<table_kind>__<hash8>.parquet)."""
    norm_tile, norm_kind, norm_hash = str(tile_hex).strip().lower(), str(table_kind).strip().lower(), str(short_hash).strip().lower()
    if not _H3_RES6_HEX_RE.match(norm_tile):
        logger.error(f"[REG-VAL-11] Invalid H3 Res 6 tile hex for v3 partition filename: {tile_hex!r}")
        raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 tile hex for v3 partition filename: {tile_hex!r}")
    if norm_kind not in _V3_VALID_TABLE_KINDS:
        logger.error(f"[REG-VAL-11] Invalid Valhalla cache table_kind for v3 partition filename: {table_kind!r}")
        raise ValueError(f"[REG-VAL-11] Invalid Valhalla cache table_kind for v3 partition filename: {table_kind!r}")
    if not _SHORT_HASH_RE.match(norm_hash):
        logger.error(f"[REG-VAL-11] Invalid short_hash for v3 partition filename: {short_hash!r}")
        raise ValueError(f"[REG-VAL-11] Invalid short_hash for v3 partition filename: {short_hash!r}")
    return f"{norm_tile}__{norm_kind}__{norm_hash[:8]}.parquet"


def write_valhalla_v3_manifests_atomic(
    v3_paths: Dict[str, Any],
    table_updates: Optional[Dict[str, Any]] = None,
    lineage_hashes: Optional[Dict[str, str]] = None,
) -> Tuple[Path, Optional[Path]]:
    """[REG-VAL-11] Atomically merges and persists h3_res6_v3 cache_manifest.json and profile_cache_manifest.json."""
    updates = table_updates if table_updates is not None else {}
    unknown = sorted(k for k in updates if k not in _V3_SHARED_TABLES and k not in _V3_PROFILE_TABLES)
    if unknown:
        logger.error(f"[REG-VAL-11] Unknown h3_res6_v3 cache table(s): {unknown}")
        raise ValueError(f"[REG-VAL-11] Unknown h3_res6_v3 cache table(s): {unknown}")
    shared_updates = {k: v for k, v in updates.items() if k in _V3_SHARED_TABLES}
    profile_updates = {k: v for k, v in updates.items() if k in _V3_PROFILE_TABLES}
    lin = lineage_hashes if lineage_hashes is not None else {}

    cache_dir, manifest_path = Path(v3_paths["cache_dir"]), Path(v3_paths["manifest_path"])
    osm_bundle_id, osm_graph_hash = str(v3_paths["osm_bundle_id"]), str(v3_paths["osm_graph_hash"])
    tiles_hash, gtfs_bundle_hash = str(v3_paths["tiles_hash"]), str(v3_paths["gtfs_bundle_hash"])
    profile_id = str(v3_paths["profile_id"]) if "profile_id" in v3_paths else ""
    profile_cache_dir = Path(v3_paths["profile_cache_dir"]) if "profile_cache_dir" in v3_paths else None
    profile_manifest_path = Path(v3_paths["profile_manifest_path"]) if "profile_manifest_path" in v3_paths else None
    cache_dir.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    written_profile_manifest: Optional[Path] = None

    with valhalla_cache_write_lock(cache_dir):
        existing_main: Dict[str, Any] = {}
        if manifest_path.is_file():
            try:
                raw_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(raw_doc, dict): existing_main = raw_doc
            except (OSError, ValueError) as err:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable v3 cache manifest {manifest_path}: {err}")
        merged_tables: Dict[str, Any] = dict(existing_main["tables"]) if ("tables" in existing_main and isinstance(existing_main["tables"], dict)) else {}
        merged_profiles: Dict[str, Any] = dict(existing_main["profiles"]) if ("profiles" in existing_main and isinstance(existing_main["profiles"], dict)) else {}
        eff_orig = str(lin["overture_origins_hash"]) if "overture_origins_hash" in lin else str(existing_main["overture_origins_hash"]) if "overture_origins_hash" in existing_main else ""
        eff_tgt = str(lin["overture_targets_hash"]) if "overture_targets_hash" in lin else str(existing_main["overture_targets_hash"]) if "overture_targets_hash" in existing_main else ""
        eff_rcfg = str(lin["routing_cfg_hash"]) if "routing_cfg_hash" in lin else str(existing_main["routing_cfg_hash"]) if "routing_cfg_hash" in existing_main else ""

        merge_batches: List[Tuple[Dict[str, Any], Dict[str, Any]]] = [(shared_updates, merged_tables)]
        merged_prof_tables: Dict[str, Any] = {}
        if profile_updates and profile_id and profile_cache_dir is not None and profile_manifest_path is not None:
            profile_cache_dir.mkdir(parents=True, exist_ok=True)
            if profile_manifest_path.is_file():
                try:
                    raw_p = json.loads(profile_manifest_path.read_text(encoding="utf-8"))
                    if isinstance(raw_p, dict) and "tables" in raw_p and isinstance(raw_p["tables"], dict):
                        merged_prof_tables = dict(raw_p["tables"])
                except (OSError, ValueError) as err:
                    logger.warning(f"[REG-VAL-11] Ignoring unreadable v3 profile manifest {profile_manifest_path}: {err}")
            merge_batches.append((profile_updates, merged_prof_tables))

        for src_updates, dst_tables in merge_batches:
            for t_name, t_payload in src_updates.items():
                prev_tbl = dict(dst_tables[t_name]) if (t_name in dst_tables and isinstance(dst_tables[t_name], dict)) else {}
                inc_tbl = dict(t_payload) if isinstance(t_payload, dict) else {}
                inc_tiles = inc_tbl.pop("tiles", None)
                prev_tiles = dict(prev_tbl["tiles"]) if ("tiles" in prev_tbl and isinstance(prev_tbl["tiles"], dict)) else {}
                prev_tbl.update(inc_tbl)
                if isinstance(inc_tiles, dict) or prev_tiles:
                    if isinstance(inc_tiles, dict):
                        for t_hex, t_meta in inc_tiles.items():
                            m_e = dict(t_meta) if isinstance(t_meta, dict) else {}
                            if t_name not in ("shared_isochrones", "transit_isochrones"):
                                if "overture_origins_hash" not in m_e: m_e["overture_origins_hash"] = eff_orig
                                if "overture_targets_hash" not in m_e: m_e["overture_targets_hash"] = eff_tgt
                                if "routing_cfg_hash" not in m_e: m_e["routing_cfg_hash"] = eff_rcfg
                            if "updated_at_utc" not in m_e: m_e["updated_at_utc"] = now_iso
                            prev_tiles[str(t_hex).strip().lower()] = m_e
                    comp_c = sum(1 for v in prev_tiles.values() if isinstance(v, dict) and "status" in v and v["status"] == "complete")
                    tot_c = len(prev_tiles)
                    tot_r = sum(int(v["rows"]) for v in prev_tiles.values() if isinstance(v, dict) and "rows" in v and v["rows"] is not None)
                    tot_b = sum(int(v["size_bytes"]) for v in prev_tiles.values() if isinstance(v, dict) and "size_bytes" in v and v["size_bytes"] is not None)
                    prev_tbl.update({"tiles": prev_tiles, "complete_tiles_count": comp_c, "total_tiles_count": tot_c, "is_complete_n_of_n": tot_c > 0 and comp_c == tot_c, "total_rows": tot_r, "size_mb": round(tot_b / (1024.0 * 1024.0), 4)})
                dst_tables[t_name] = prev_tbl

        if profile_updates and profile_id and profile_cache_dir is not None and profile_manifest_path is not None:
            prof_doc: Dict[str, Any] = {
                "schema_version": "infra_v3", "cache_layout": "h3_res6_v3",
                "osm_bundle_id": osm_bundle_id, "osm_graph_hash": osm_graph_hash,
                "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "gtfs_bundle_hash": gtfs_bundle_hash,
                "profile_id": profile_id,
                "transit_reference_date": str(v3_paths["transit_reference_date"]) if "transit_reference_date" in v3_paths else "",
                "transit_reference_time": str(v3_paths["transit_reference_time"]) if "transit_reference_time" in v3_paths else "",
                "overture_origins_hash": eff_orig, "overture_targets_hash": eff_tgt, "routing_cfg_hash": eff_rcfg,
                "updated_at_utc": now_iso, "tables": merged_prof_tables,
            }
            tmp_prof = profile_cache_dir / f".profile_cache_manifest.json.tmp.{os.getpid()}"
            try:
                tmp_prof.write_text(json.dumps(prof_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                os.replace(tmp_prof, profile_manifest_path)
            except Exception as exc:
                tmp_prof.unlink(missing_ok=True)
                logger.error(f"[REG-VAL-11] Failed to write v3 profile manifest {profile_manifest_path}: {exc}")
                raise RuntimeError(f"[REG-VAL-11] Failed to write v3 profile manifest {profile_manifest_path}: {exc}") from exc
            written_profile_manifest = profile_manifest_path
            merged_profiles[profile_id] = {"profile_manifest": f"profiles/{profile_cache_dir.name}/profile_cache_manifest.json", "gtfs_bundle_hash": gtfs_bundle_hash, "updated_at_utc": now_iso}

        main_doc: Dict[str, Any] = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3",
            "osm_bundle_id": osm_bundle_id, "osm_graph_hash": osm_graph_hash,
            "tiles_hash": tiles_hash, "graph_fingerprint": tiles_hash, "graph_hash": tiles_hash,
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "overture_origins_hash": eff_orig, "overture_targets_hash": eff_tgt, "routing_cfg_hash": eff_rcfg,
            "updated_at_utc": now_iso,
            "osm_fingerprint_inputs": v3_paths["osm_manifest"] if "osm_manifest" in v3_paths else {},
            "fingerprint_inputs": v3_paths["manifest"] if "manifest" in v3_paths else {},
            "tables": merged_tables, "profiles": merged_profiles,
        }
        tmp_main = cache_dir / f".cache_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_main.write_text(json.dumps(main_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_main, manifest_path)
        except Exception as exc:
            tmp_main.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] Failed to write v3 cache manifest {manifest_path}: {exc}")
            raise RuntimeError(f"[REG-VAL-11] Failed to write v3 cache manifest {manifest_path}: {exc}") from exc
    return manifest_path, written_profile_manifest
