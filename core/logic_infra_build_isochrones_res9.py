# core/logic_infra_build_isochrones_res9.py

import json, logging, os, shutil, time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import duckdb, h3.api.basic_int as h3_int, pyarrow as pa, pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.logic_infra_swap_and_healthcheck import check_valhalla_multimodal_health
from core.mixins.infra_build_isochrones_res9 import InfraManifestPublisherMixin, IsoExporterMixin, IsoFetcherMixin, IsoOriginsMixin, IsoPyramidMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_polyfill_flat import polyfill_wkb_to_flat_arrow_table
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import prune_valhalla_cache, resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from core.utils.geometry.infra_maps_geojson import build_osm_and_overture_footprints_geojson, build_profile_coverage_geojson, build_profiles_bboxes_geojson, build_toi_perimeters_crescendo_geojson
from core.utils.utils_execution import format_h3_res6_partition_filename, init_polyfill_worker_threads

logger = logging.getLogger(__name__)


def _polyfill_isochrone_chunk_worker(
    wkb_rows: Sequence[Tuple[int, str, int, bytes]], succeeded_origins: Sequence[int], mode: str,
    origin_res: int, target_res: int, min_contour_min: int, chunk_path_str: str, row_group_size: int,
    pyramid_schema: bool = False,
) -> int:
    """[REG-VAL-12], [GLOBAL-ARC-45] & [GLOBAL-ARC-48] Spawn-safe H3 multi-resolution polyfill worker."""
    init_polyfill_worker_threads()
    o_res, t_res = int(origin_res), int(target_res)
    min_by_pair: Dict[Tuple[int, int], int] = {}
    if wkb_rows:
        batch = pa.Table.from_pydict({
            "origin_h3_cell": pa.array([int(r[0]) for r in wkb_rows], type=pa.int64()),
            "costing": pa.array([str(r[1]) for r in wkb_rows], type=pa.string()),
            "contour": pa.array([int(r[2]) for r in wkb_rows], type=pa.int32()),
            "geom_wkb_wgs84": pa.array([r[3] for r in wkb_rows], type=pa.binary()),
        })
        flat = polyfill_wkb_to_flat_arrow_table(batch, target_res=t_res, parent_res=min(8, t_res))
        for oc, tc, cv in zip(flat.column("origin_h3_cell").to_pylist(), flat.column("isochrone_h3_cell").to_pylist(), flat.column("contour").to_pylist()):
            key, val = (int(oc), int(tc)), int(cv)
            if min_by_pair.get(key, val + 1) > val:
                min_by_pair[key] = val
    mc = int(min_contour_min)
    for orig_c in succeeded_origins:
        oi = int(orig_c)
        self_targets: Tuple[int, ...] = (oi,) if o_res == t_res else (tuple(int(c) for c in h3_int.cell_to_children(oi, t_res)) if o_res < t_res else (int(h3_int.cell_to_parent(oi, t_res)),))
        for ti in self_targets:
            if min_by_pair.get((oi, ti), mc + 1) > mc:
                min_by_pair[(oi, ti)] = mc
    if not min_by_pair:
        return 0
    items = list(min_by_pair.items())
    n = len(items)
    orig_arr, ores_arr = pa.array([k[0] for k, _ in items], type=pa.int64()), pa.array([o_res] * n, type=pa.int16())
    tgt_arr, mode_arr, cnt_arr = pa.array([k[1] for k, _ in items], type=pa.int64()), pa.array([str(mode)] * n, type=pa.string()), pa.array([v for _, v in items], type=pa.int16())
    cols = (
        {"origin_h3": orig_arr, "origin_res": ores_arr, "target_h3": tgt_arr, "target_res": pa.array([t_res] * n, type=pa.int16()), "mode": mode_arr, "contour_min": cnt_arr}
        if pyramid_schema else {"origin_h3": orig_arr, "origin_res": ores_arr, "target_res9": tgt_arr, "mode": mode_arr, "contour_min": cnt_arr}
    )
    pq.write_table(pa.Table.from_pydict(cols), chunk_path_str, compression="zstd", row_group_size=int(row_group_size))
    return n


def execute_valhalla_isochrones(
    runner: Any, active_cfg: Dict[str, Any], toi_override: Optional[str] = None,
    modes_override: Optional[str] = None, origins_parquet: Optional[Path] = None,
    skip_health_check: bool = False, h3_res6_override: Optional[Sequence[str]] = None,
    force_rebuild: bool = False, cache_layout: str = "legacy_v2",
    habitable_origins_parquet: Optional[Path] = None, lineage_hashes: Optional[Dict[str, str]] = None,
    scope_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-48] Core incremental H3 Res 6 offline Valhalla isochrone engine (Res 9 & Pyramid v3)."""
    t0 = time.perf_counter()
    norm_scope = str(scope_filter).strip().lower() if scope_filter is not None else None
    if norm_scope is not None and norm_scope not in ("shared", "profile"):
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Invalid scope_filter={scope_filter!r}; expected 'shared', 'profile' or None."
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    if not skip_health_check:
        check_valhalla_multimodal_health(active_cfg, check_http=True)
    toi_name, bbox = runner.resolve_toi_bbox(active_cfg, toi_override=toi_override)
    if str(cache_layout).strip().lower() in ("h3_res6_v3", "pyramid"):
        all_v3 = runner.resolve_active_isochrone_profiles(active_cfg, scope="v3")
        v3_profs = runner.resolve_active_isochrone_profiles(active_cfg, modes_override=modes_override, scope="v3")
        if norm_scope is not None:
            v3_profs = [p for p in v3_profs if str(p["cache_scope"]) == norm_scope]
            if not v3_profs:
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] No active v3 isochrone profiles match scope_filter={norm_scope!r} and modes_override={modes_override!r}."
                logger.error(tagged_msg); raise ValueError(tagged_msg)
        if h3_res6_override:
            v3_req_tiles = sorted({str(t).strip().lower() for t in h3_res6_override if str(t).strip()})
        elif origins_parquet is not None:
            v3_req_tiles = sorted({f"{h3_int.cell_to_parent(item[0], 6):x}" for o_res in sorted({int(p["origin_res"]) for p in v3_profs}) for item in runner.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet)})
        else:
            v3_req_tiles = compute_toi_required_h3_res6(active_cfg, toi_slug=toi_name)
        v3_transit_dt = "" if norm_scope == "shared" else str(resolve_active_gtfs_profile(active_cfg)["transit_reference_datetime"])
        return runner.execute_pyramid_build(
            active_cfg, toi_name, v3_req_tiles, v3_profs, all_v3, v3_transit_dt, _polyfill_isochrone_chunk_worker,
            habitable_origins_parquet=habitable_origins_parquet, origins_parquet=origins_parquet,
            modes_override=modes_override, force_rebuild=force_rebuild, lineage_hashes=lineage_hashes, scope_filter=norm_scope,
        )
    if norm_scope is not None:
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] scope_filter={norm_scope!r} is only supported with cache_layout='h3_res6_v3' (got {cache_layout!r})."
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    all_profiles, profiles = runner.resolve_active_isochrone_profiles(active_cfg), runner.resolve_active_isochrone_profiles(active_cfg, modes_override=modes_override)
    selected_modes = [str(p["mode"]) for p in profiles]
    is_all_modes = set(selected_modes) == {str(p["mode"]) for p in all_profiles}
    cache_info = resolve_valhalla_cache_paths(active_cfg)
    out_dir, is_v2, gtfs_hash = Path(cache_info["isochrones_res9_dir"]), str(cache_info["cache_layout"]) == "h3_res6_v2", str(cache_info["gtfs_bundle_hash"])
    out_dir.mkdir(parents=True, exist_ok=True)
    disk_parts = list_h3_res6_partitions(out_dir)
    tiles_meta: Dict[str, Any] = {}
    prof_mp: Path = cache_info["profile_manifest_path"]
    if prof_mp.is_file():
        prev_t = json.loads(prof_mp.read_text(encoding="utf-8")).get("tables", {}).get("valhalla_isochrones_res9", {}).get("tiles")
        if isinstance(prev_t, dict):
            tiles_meta = prev_t
    pq_origins_by_tile: Dict[str, Dict[int, List[Tuple[int, float, float]]]] = {}
    if origins_parquet is not None:
        for o_res in sorted({int(p["origin_res"]) for p in profiles}):
            for item in runner.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet):
                pq_origins_by_tile.setdefault(f"{h3_int.cell_to_parent(item[0], 6):x}", {}).setdefault(o_res, []).append(item)
    req_tiles: List[str] = (
        sorted({str(t).strip().lower() for t in h3_res6_override if str(t).strip()}) if h3_res6_override
        else (sorted(pq_origins_by_tile.keys()) if origins_parquet is not None else compute_toi_required_h3_res6(active_cfg, toi_slug=toi_name))
    )
    if not force_rebuild and not modes_override and origins_parquet is None:
        skipped_tiles = [t for t in req_tiles if isinstance(tiles_meta.get(t), dict) and tiles_meta[t].get("status") == "complete" and t in disk_parts]
        tiles_to_build = [t for t in req_tiles if t not in set(skipped_tiles)]
    else:
        skipped_tiles, tiles_to_build = [], list(req_tiles)
    transit_dt = str(resolve_active_gtfs_profile(active_cfg)["transit_reference_datetime"])
    tmp_chunks_dir: Path = cache_info["cache_dir"] / f".iso_chunks_{os.getpid()}"
    shutil.rmtree(tmp_chunks_dir, ignore_errors=True)
    tmp_chunks_dir.mkdir(parents=True, exist_ok=True)
    try:
        skipped_by_mode, updated_tiles = runner.run_pipelined_isochrone_tiles(
            active_cfg, cache_info, out_dir, tmp_chunks_dir, tiles_to_build, profiles, selected_modes, tiles_meta,
            pq_origins_by_tile, origins_parquet, modes_override, force_rebuild, is_all_modes, transit_dt, _polyfill_isochrone_chunk_worker,
        )
        mode_stats = runner.compute_partitioned_mode_stats(active_cfg, out_dir)
        ratio = runner.verify_multimodal_gtfs_coverage(mode_stats, min_ratio=float(active_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"]))
        elapsed_s = time.perf_counter() - t0
        summary = runner.format_and_persist_manifest(cache_info, toi_name, mode_stats, out_dir, elapsed_s, updated_tiles=updated_tiles)
        logger.info("\n" + summary)
        final_parts = list_h3_res6_partitions(out_dir)
        return {
            "toi": toi_name, "fingerprint": cache_info["fingerprint"], "output_path": out_dir, "output_dir": out_dir,
            "required_tiles": req_tiles, "computed_tiles": tiles_to_build, "skipped_tiles": skipped_tiles,
            "tile_paths": [final_parts.get(t, out_dir / (format_h3_res6_partition_filename(t, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={t}.parquet")) for t in req_tiles],
            "mode_stats": mode_stats, "skipped_400": skipped_by_mode, "transit_vs_pedestrian_ratio": ratio, "elapsed_s": round(elapsed_s, 2), "summary": summary,
        }
    finally:
        shutil.rmtree(tmp_chunks_dir, ignore_errors=True)


def export_infra_maps(
    config: Mapping[str, Any], profile_override: Optional[str] = None, conn: Optional[duckdb.DuckDBPyConnection] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [REG-VAL-11] Exports the 4 geojson.io diagnostic maps atomically into global.infra_maps_dir."""
    maps_raw = str(config["global.infra_maps_dir"]).strip().strip('"').strip("'")
    if not maps_raw:
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-25] Empty global.infra_maps_dir configuration.")
    maps_dir = Path(maps_raw)
    norm_prof = profile_override.strip().strip('"').strip("'") if (profile_override is not None and profile_override.strip()) else None
    try:
        prof = resolve_active_gtfs_profile(config, profile_id_override=norm_prof)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GTFS profile selection: {exc}") from exc
    eff_cfg = dict(config)
    eff_cfg["global.active_gtfs_profile"], eff_cfg["global.active_osm_bundle"] = str(prof["profile_id"]), str(prof["osm_bundle_id"])
    cache_info = resolve_valhalla_cache_paths(eff_cfg)
    pid, th = str(cache_info["profile_id"]), str(cache_info["tiles_hash"])
    owned_conn: Optional[duckdb.DuckDBPyConnection] = None
    active_conn = conn
    if active_conn is None and "global.overture_base_dir" in eff_cfg:
        act_dir = Path(str(eff_cfg["global.overture_base_dir"]).strip().strip('"').strip("'")) / "active"
        if act_dir.is_dir() and any(act_dir.glob("*/raw_divisions_division_area_*.parquet")):
            owned_conn = get_duckdb_connection({"engine.mode": "memory", "engine.temp_dir": str(eff_cfg["engine.temp_dir"])}, context_id="infra_maps_geojson")
            active_conn = owned_conn
    try:
        p1, p2 = build_profiles_bboxes_geojson(eff_cfg), build_toi_perimeters_crescendo_geojson(eff_cfg, conn=active_conn)
        p3, p4 = build_profile_coverage_geojson(eff_cfg, profile_id_override=pid), build_osm_and_overture_footprints_geojson(eff_cfg, conn=active_conn)
    finally:
        if owned_conn is not None:
            owned_conn.close()
    maps_dir.mkdir(parents=True, exist_ok=True)
    files_out: Dict[str, Path] = {}
    counts_out: Dict[str, int] = {}
    for key, fname, payload in (
        ("profiles_bboxes", "01_profiles_bboxes.geojson", p1), ("toi_perimeters_crescendo", "02_toi_perimeters_crescendo.geojson", p2),
        ("profile_coverage", f"03_{pid}__{th}_coverage.geojson", p3), ("osm_and_overture_footprints", "04_osm_and_overture_footprints.geojson", p4),
    ):
        out_path, tmp_path = maps_dir / fname, maps_dir / f".{fname}.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, out_path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Atomic GeoJSON write failed for '{out_path.as_posix()}': {exc}") from exc
        files_out[key], counts_out[key] = out_path, len(payload["features"])
    return {"maps_dir": maps_dir, "profile_id": pid, "tiles_hash": th, "files": files_out, "feature_counts": counts_out}


class InfraBuildIsochronesRes9Processor(InfraManifestPublisherMixin, IsoPyramidMixin, IsoOriginsMixin, IsoFetcherMixin, IsoExporterMixin, BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] OSM-only shared H3 Res 6 pyramid v3 isochrones & infra_manifest publisher."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _inspect_pyramid_coverage(
        self, v3_paths: Dict[str, Any], req_tiles: Sequence[str], min_tr_ratio: float = 0.0,
    ) -> Tuple[List[str], List[str], List[str], Optional[float], bool]:
        _ = min_tr_ratio
        sh_dir, m_path = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["manifest_path"])
        if not (sh_dir.is_dir() and m_path.is_file()):
            return list(req_tiles), [], [], None, False
        m_doc = json.loads(m_path.read_text(encoding="utf-8"))
        if not isinstance(m_doc, dict) or m_doc.get("osm_graph_hash") != v3_paths["osm_graph_hash"]:
            return list(req_tiles), [], [], None, False
        sh_meta = m_doc.get("tables", {}).get("shared_isochrones", {}).get("tiles")
        if not isinstance(sh_meta, dict):
            return list(req_tiles), [], [], None, False
        sh_parts = list_h3_res6_partitions(sh_dir)
        missing: List[str] = []; satisfied: List[str] = []; sentinels: List[str] = []
        for t in req_tiles:
            sm = sh_meta.get(t)
            if t in sh_parts and sh_parts[t].is_file() and isinstance(sm, dict) and sm.get("status") == "complete":
                satisfied.append(t)
                if sm.get("sentinel") or int(sm.get("rows", 0)) == 0:
                    sentinels.append(t)
            else:
                missing.append(t)
        if missing:
            return missing, satisfied, sorted(sentinels), None, False
        pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        for t in req_tiles:
            ParquetContractValidator.validate_file(self.conn, sh_parts[t], pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
        return [], satisfied, sorted(sentinels), None, True

    def process_build_isochrones_res9(
        self, run_dir: Path, out_dir: Path, skip_health_check: bool = True,
        cache_layout: str = "h3_res6_v3", habitable_origins_parquet: Optional[Path] = None,
        publish_manifest: bool = True,
    ) -> Dict[str, Any]:
        if str(cache_layout).strip().lower() not in ("h3_res6_v3", "pyramid"):
            tagged_msg = f"[REG-VAL-12] Unsupported Stage 40 cache_layout={cache_layout!r}: legacy_v2 is retired; use 'h3_res6_v3'."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        toi_name, _ = IsoOriginsMixin.resolve_toi_bbox(self.config)
        req_tiles = compute_toi_required_h3_res6(self.config, toi_slug=toi_name)
        force_rebuild = bool(self.config["infra_build_isochrones_res9.force_rebuild_isochrones"])
        missing_t, skipped_t, sentinel_t, v3_reused_ratio, is_idemp = (
            (list(req_tiles), [], [], None, False) if force_rebuild else self._inspect_pyramid_coverage(v3_paths, req_tiles)
        )
        if is_idemp and not missing_t:
            status, computed_t, v3_ratio, complete_n = "skipped_idempotent", [], v3_reused_ratio, True
            logger.info(f"[REG-VAL-12] Skipping shared OSM pyramid v3 isochrones rebuild (idempotent hit: TOI={toi_name}, tiles={len(req_tiles)}, sentinels={len(sentinel_t)}).")
        else:
            res_iso = execute_valhalla_isochrones(
                self, self.config, toi_override=toi_name, h3_res6_override=list(req_tiles) if force_rebuild else missing_t,
                force_rebuild=force_rebuild, skip_health_check=skip_health_check, cache_layout="h3_res6_v3",
                habitable_origins_parquet=habitable_origins_parquet, scope_filter="shared",
            )
            v3_ratio, computed_t = res_iso["transit_vs_pedestrian_ratio"], list(res_iso["computed_tiles"])
            sentinel_t, skipped_t, complete_n = sorted(set(sentinel_t) | set(res_iso["sentinel_tiles"])), [t for t in req_tiles if t not in set(computed_t)], bool(res_iso["complete_n_of_n"])
            status = "rebuilt" if (force_rebuild or len(computed_t) == len(req_tiles)) else "rebuilt_incremental"
        if publish_manifest:
            infra_mp = self.publish_infra_manifest_atomic(config=self.config, graph_hash=str(v3_paths["tiles_hash"]), toi_name=toi_name, run_id=run_dir.name, v3_paths=v3_paths)
            maps_raw = str(self.config["global.infra_maps_dir"]).strip().strip('"').strip("'")
            maps_s = export_infra_maps(self.config) if (maps_raw and not (infra_mp.is_absolute() and not Path(maps_raw).is_absolute())) else None
            pruned_r = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config["infra_build_isochrones_res9.prune_obsolete_cache"]) else None
            mp_str, maps_str, pruned_v = infra_mp.as_posix(), (maps_s["maps_dir"].as_posix() if maps_s is not None else "skipped"), (pruned_r if pruned_r is not None else "skipped")
        else:
            mp_str, maps_str, pruned_v = "deferred_to_stage50", "deferred_to_stage50", "deferred_to_stage50"
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        sh_parts = list_h3_res6_partitions(sh_dir)
        val_parts = [sh_parts.get(t, sh_dir / format_h3_res6_v3_partition_filename(t, "isochrones_shared", str(v3_paths["osm_graph_hash"]))) for t in req_tiles]
        comp_parts = [sh_parts.get(t, sh_dir / format_h3_res6_v3_partition_filename(t, "isochrones_shared", str(v3_paths["osm_graph_hash"]))) for t in computed_t]
        v3_summary: Dict[str, Any] = {
            "cache_layout": "h3_res6_v3", "scope_filter": "shared", "status": status, "toi": toi_name,
            "osm_graph_hash": str(v3_paths["osm_graph_hash"]), "tiles_hash": str(v3_paths["tiles_hash"]),
            "graph_hash": str(v3_paths["tiles_hash"]), "profile_id": str(v3_paths["profile_id"]),
            "output_path": sh_dir, "output_dir": sh_dir, "shared_isochrones_dir": sh_dir, "transit_isochrones_dir": tr_dir,
            "required_tiles": req_tiles, "computed_tiles": computed_t, "skipped_tiles": skipped_t, "sentinel_tiles": sentinel_t,
            "complete_n_of_n": complete_n, "validated_partitions": val_parts, "computed_partitions": comp_parts,
            "manifest_path": Path(v3_paths["manifest_path"]).as_posix(), "profile_manifest_path": Path(v3_paths["profile_manifest_path"]).as_posix(),
            "transit_vs_pedestrian_ratio": v3_ratio, "infra_manifest_path": mp_str, "infra_maps_dir": maps_str, "pruned_cache": pruned_v,
        }
        if bool(self.config["infra_build_isochrones_res9.export_ascii_reports"]):
            self.generate_infra_isochrones_report(out_dir, v3_summary)
        return v3_summary
