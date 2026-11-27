# tools/build_valhalla_isochrones.py

import argparse, json, logging, multiprocessing, os, shutil, sys, time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import h3.api.basic_int as h3_int, pyarrow as pa, pyarrow.parquet as pq

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import CONFIG
from core.udfs.udfs_polyfill_flat import polyfill_wkb_to_flat_arrow_table
from core.utils.execution.exec_valhalla_h3_partitions import compute_required_h3_res6, list_h3_res6_partitions
from core.utils.utils_execution import format_h3_res6_partition_filename, get_thread_valhalla_session, resolve_active_gtfs_profile, resolve_valhalla_cache_paths
from tools.base_tool import BaseCLITool
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.build_valhalla_isochrones import IsoExporterMixin, IsoFetcherMixin, IsoOriginsMixin

logger = logging.getLogger(__name__)


def _polyfill_isochrone_chunk_worker(
    wkb_rows: Sequence[Tuple[int, str, int, bytes]], succeeded_origins: Sequence[int], mode: str,
    origin_res: int, target_res: int, min_contour_min: int, chunk_path_str: str, row_group_size: int,
) -> int:
    """[REG-VAL-12], [GLOBAL-ARC-45] & [GLOBAL-ARC-48] Spawn-safe H3 Res 9 polyfill worker."""
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    min_by_pair: Dict[Tuple[int, int], int] = {}
    if wkb_rows:
        batch = pa.Table.from_pydict({
            "origin_h3_cell": pa.array([int(r[0]) for r in wkb_rows], type=pa.int64()),
            "costing": pa.array([str(r[1]) for r in wkb_rows], type=pa.string()),
            "contour": pa.array([int(r[2]) for r in wkb_rows], type=pa.int32()),
            "geom_wkb_wgs84": pa.array([r[3] for r in wkb_rows], type=pa.binary()),
        })
        flat = polyfill_wkb_to_flat_arrow_table(batch, target_res=target_res, parent_res=8)
        for oc, tc, cv in zip(flat.column("origin_h3_cell").to_pylist(), flat.column("isochrone_h3_cell").to_pylist(), flat.column("contour").to_pylist()):
            key, val = (int(oc), int(tc)), int(cv)
            prev = min_by_pair.get(key)
            if prev is None or val < prev:
                min_by_pair[key] = val
    mc = int(min_contour_min)
    for orig_c in succeeded_origins:
        oi = int(orig_c)
        for ti in ((oi,) if origin_res == 9 else tuple(int(c) for c in h3_int.cell_to_children(oi, 9))):
            prev = min_by_pair.get((oi, ti))
            if prev is None or mc < prev:
                min_by_pair[(oi, ti)] = mc
    if not min_by_pair:
        return 0
    items = list(min_by_pair.items())
    n = len(items)
    tbl = pa.Table.from_pydict({
        "origin_h3": pa.array([k[0] for k, _ in items], type=pa.int64()),
        "origin_res": pa.array([int(origin_res)] * n, type=pa.int16()),
        "target_res9": pa.array([k[1] for k, _ in items], type=pa.int64()),
        "mode": pa.array([str(mode)] * n, type=pa.string()),
        "contour_min": pa.array([v for _, v in items], type=pa.int16()),
    })
    pq.write_table(tbl, chunk_path_str, compression="zstd", row_group_size=int(row_group_size))
    return n


class ValhallaIsochronesTool(IsoOriginsMixin, IsoFetcherMixin, IsoExporterMixin, BaseCLITool):
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-48] Incremental H3 Res 6 offline Valhalla H3 Res 9 isochrone generator."""

    def execute(
        self, toi_override: Optional[str] = None, modes_override: Optional[str] = None,
        origins_parquet: Optional[Path] = None, skip_health_check: bool = False,
        config_override: Optional[Dict[str, Any]] = None, h3_res6_override: Optional[Sequence[str]] = None,
        force_rebuild: bool = False,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        active_cfg = config_override if config_override is not None else self.config
        if not skip_health_check:
            TransitBaselineTool.check_valhalla_multimodal_health(active_cfg, check_http=True)
        toi_name, bbox = self.resolve_toi_bbox(active_cfg, toi_override=toi_override)
        all_profiles = self.resolve_active_isochrone_profiles(active_cfg)
        profiles = self.resolve_active_isochrone_profiles(active_cfg, modes_override=modes_override)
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
                for item in self.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet):
                    pq_origins_by_tile.setdefault(f"{h3_int.cell_to_parent(item[0], 6):x}", {}).setdefault(o_res, []).append(item)
        req_tiles: List[str] = (
            sorted({str(t).strip().lower() for t in h3_res6_override if str(t).strip()})
            if h3_res6_override
            else (sorted(pq_origins_by_tile.keys()) if origins_parquet is not None else compute_required_h3_res6(bbox))
        )
        if not force_rebuild and not modes_override and origins_parquet is None:
            skipped_tiles = [t for t in req_tiles if isinstance(tiles_meta.get(t), dict) and tiles_meta[t].get("status") == "complete" and t in disk_parts]
            tiles_to_build = [t for t in req_tiles if t not in set(skipped_tiles)]
        else:
            skipped_tiles, tiles_to_build = [], list(req_tiles)
        api_urls = [str(u).rstrip("/") for u in active_cfg["global.valhalla_isochrone_api_urls"]]
        http_workers = int(active_cfg["global.valhalla_isochrone_http_workers"])
        polyfill_workers = int(active_cfg["global.valhalla_isochrone_polyfill_workers"])
        timeout_sec = int(active_cfg["global.valhalla_isochrone_timeout_sec"])
        chunk_size = max(1, int(active_cfg["global.valhalla_isochrone_chunk_size"]))
        rg_size = int(active_cfg["global.parquet_row_group_size"])
        transit_dt = str(resolve_active_gtfs_profile(active_cfg)["transit_reference_datetime"])
        tmp_chunks_dir: Path = cache_info["cache_dir"] / f".iso_chunks_{os.getpid()}"
        shutil.rmtree(tmp_chunks_dir, ignore_errors=True)
        tmp_chunks_dir.mkdir(parents=True, exist_ok=True)
        skipped_by_mode: Dict[str, int] = {m: 0 for m in selected_modes}
        updated_tiles: Dict[str, Dict[str, Any]] = {}
        try:
            pending: Set[Future[int]] = set()
            max_inflight, chunk_idx = max(2, polyfill_workers * 2), 0
            if tiles_to_build:
                http_pool = ThreadPoolExecutor(max_workers=max(1, http_workers))
                pool = ProcessPoolExecutor(max_workers=max(1, polyfill_workers), mp_context=multiprocessing.get_context("spawn"))
                aborted = False
                try:
                    for tile_hex in tiles_to_build:
                        tile_path, tile_chunks_dir = out_dir / (format_h3_res6_partition_filename(tile_hex, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={tile_hex}.parquet"), tmp_chunks_dir / tile_hex
                        tile_chunks_dir.mkdir(parents=True, exist_ok=True)
                        orig_by_mode = (
                            {str(p["mode"]): pq_origins_by_tile.get(tile_hex, {}).get(int(p["origin_res"]), []) for p in profiles}
                            if origins_parquet is not None
                            else self.build_tile_missing_origins(tile_hex, profiles, tile_path=tile_path, force_rebuild=force_rebuild, replace_modes=bool(modes_override))
                        )
                        for prof in profiles:
                            mode, o_res, t_res = str(prof["mode"]), int(prof["origin_res"]), int(prof["target_res"])
                            min_c, orig_items = min(int(c) for c in prof["contours"]), orig_by_mode.get(mode, [])
                            for start in range(0, len(orig_items), chunk_size):
                                wkb_rows, ok_origs, sk_400 = self.fetch_isochrone_wkb_chunk(
                                    api_urls, orig_items[start : start + chunk_size], prof, transit_dt, timeout_sec, http_workers, start, http_pool=http_pool
                                )
                                skipped_by_mode[mode] += sk_400
                                if wkb_rows or ok_origs:
                                    c_path = tile_chunks_dir / f"chunk_{mode}_{chunk_idx:05d}.parquet"
                                    chunk_idx += 1
                                    pending.add(pool.submit(_polyfill_isochrone_chunk_worker, wkb_rows, ok_origs, mode, o_res, t_res, min_c, c_path.as_posix(), rg_size))
                                    while len(pending) >= max_inflight:
                                        done, pending = wait(pending, return_when=FIRST_COMPLETED)
                                        for fut in done:
                                            fut.result()
                        while pending:
                            done, pending = wait(pending, return_when=FIRST_COMPLETED)
                            for fut in done:
                                fut.result()
                        merge_ex = (not force_rebuild) and tile_path.is_file()
                        part_res = self.reduce_and_export_isochrones_atomic(
                            active_cfg, tile_chunks_dir, tile_path, selected_modes, merge_existing=merge_ex,
                            merge_same_modes=merge_ex and (not bool(modes_override)), lock_dir=cache_info["cache_dir"],
                        )
                        shutil.rmtree(tile_chunks_dir, ignore_errors=True)
                        prev_st = tiles_meta.get(tile_hex, {}).get("status") if isinstance(tiles_meta.get(tile_hex), dict) else None
                        updated_tiles[tile_hex] = {
                            "status": "complete" if (origins_parquet is None and (is_all_modes or prev_st == "complete")) else "partial",
                            "rows": part_res["rows"], "size_bytes": part_res["size_bytes"], "origins_r8": part_res["origins_r8"],
                            "origins_r9": part_res["origins_r9"], "updated_at_utc": datetime.now(timezone.utc).isoformat(),
                        }
                except Exception as exc:
                    aborted = True
                    for pf in pending:
                        pf.cancel()
                    pool.shutdown(wait=False, cancel_futures=True)
                    http_pool.shutdown(wait=False, cancel_futures=True)
                    tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Isochrone build pipeline failed: {exc}"
                    logger.error(tagged_msg)
                    raise RuntimeError(tagged_msg) from exc
                finally:
                    if not aborted:
                        pool.shutdown(wait=True)
                        http_pool.shutdown(wait=True)
                    get_thread_valhalla_session(close_all=True)
            mode_stats = self.compute_partitioned_mode_stats(active_cfg, out_dir)
            ratio = self.verify_multimodal_gtfs_coverage(mode_stats, min_ratio=float(active_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"]))
            elapsed_s = time.perf_counter() - t0
            summary = self.format_and_persist_manifest(cache_info, toi_name, mode_stats, out_dir, elapsed_s, updated_tiles=updated_tiles)
            logger.info("\n" + summary)
            final_parts = list_h3_res6_partitions(out_dir)
            return {
                "toi": toi_name, "fingerprint": cache_info["fingerprint"], "output_path": out_dir, "output_dir": out_dir,
                "required_tiles": req_tiles, "computed_tiles": tiles_to_build, "skipped_tiles": skipped_tiles,
                "tile_paths": [final_parts.get(t, out_dir / (format_h3_res6_partition_filename(t, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={t}.parquet")) for t in req_tiles], "mode_stats": mode_stats,
                "skipped_400": skipped_by_mode, "transit_vs_pedestrian_ratio": ratio, "elapsed_s": round(elapsed_s, 2), "summary": summary,
            }
        finally:
            shutil.rmtree(tmp_chunks_dir, ignore_errors=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build offline Valhalla H3 Res 9 isochrones partitioned by H3 Res 6.")
    for flag, hlp in (("--toi", "TOI key."), ("--modes", "Comma-separated modes subset."), ("--h3-res6", "Comma-separated H3 Res 6 hex tile IDs.")):
        parser.add_argument(flag, type=str, default=None, help=hlp)
    parser.add_argument("--origins-parquet", type=Path, default=None, help="Optional Parquet file supplying H3 origins.")
    parser.add_argument("--force-rebuild", action="store_true", help="Force full rebuild of target H3 Res 6 tiles.")
    parser.add_argument("--skip-health-check", action="store_true", help="Skip live Valhalla multimodal health guard.")
    cli_args = parser.parse_args()
    h3_ov = [t.strip() for t in cli_args.h3_res6.split(",") if t.strip()] if cli_args.h3_res6 else None
    ValhallaIsochronesTool(config=CONFIG).execute(
        toi_override=cli_args.toi, modes_override=cli_args.modes, origins_parquet=cli_args.origins_parquet,
        skip_health_check=bool(cli_args.skip_health_check), h3_res6_override=h3_ov, force_rebuild=bool(cli_args.force_rebuild),
    )
