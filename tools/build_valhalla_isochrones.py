# tools/build_valhalla_isochrones.py

import argparse, json, logging, os, shutil, sys, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import h3.api.basic_int as h3_int, pyarrow as pa, pyarrow.parquet as pq

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import CONFIG
from core.udfs.udfs_polyfill_flat import polyfill_wkb_to_flat_arrow_table
from core.utils.utils_execution import compute_toi_required_h3_res6, format_h3_res6_partition_filename, init_polyfill_worker_threads, list_h3_res6_partitions, resolve_active_gtfs_profile, resolve_valhalla_cache_paths
from tools.base_tool import BaseCLITool
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.build_valhalla_isochrones import IsoExporterMixin, IsoFetcherMixin, IsoOriginsMixin, IsoPyramidMixin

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
            prev = min_by_pair.get(key)
            if prev is None or val < prev:
                min_by_pair[key] = val
    mc = int(min_contour_min)
    for orig_c in succeeded_origins:
        oi = int(orig_c)
        if o_res == t_res:
            self_targets: Tuple[int, ...] = (oi,)
        elif o_res < t_res:
            self_targets = tuple(int(c) for c in h3_int.cell_to_children(oi, t_res))
        else:
            self_targets = (int(h3_int.cell_to_parent(oi, t_res)),)
        for ti in self_targets:
            prev = min_by_pair.get((oi, ti))
            if prev is None or mc < prev:
                min_by_pair[(oi, ti)] = mc
    if not min_by_pair:
        return 0
    items = list(min_by_pair.items())
    n = len(items)
    if pyramid_schema:
        tbl = pa.Table.from_pydict({
            "origin_h3": pa.array([k[0] for k, _ in items], type=pa.int64()),
            "origin_res": pa.array([o_res] * n, type=pa.int16()),
            "target_h3": pa.array([k[1] for k, _ in items], type=pa.int64()),
            "target_res": pa.array([t_res] * n, type=pa.int16()),
            "mode": pa.array([str(mode)] * n, type=pa.string()),
            "contour_min": pa.array([v for _, v in items], type=pa.int16()),
        })
    else:
        tbl = pa.Table.from_pydict({
            "origin_h3": pa.array([k[0] for k, _ in items], type=pa.int64()),
            "origin_res": pa.array([o_res] * n, type=pa.int16()),
            "target_res9": pa.array([k[1] for k, _ in items], type=pa.int64()),
            "mode": pa.array([str(mode)] * n, type=pa.string()),
            "contour_min": pa.array([v for _, v in items], type=pa.int16()),
        })
    pq.write_table(tbl, chunk_path_str, compression="zstd", row_group_size=int(row_group_size))
    return n


class ValhallaIsochronesTool(IsoPyramidMixin, IsoOriginsMixin, IsoFetcherMixin, IsoExporterMixin, BaseCLITool):
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-48] Incremental H3 Res 6 offline Valhalla isochrone generator (Res 9 & Pyramid v3)."""

    def execute(
        self, toi_override: Optional[str] = None, modes_override: Optional[str] = None,
        origins_parquet: Optional[Path] = None, skip_health_check: bool = False,
        config_override: Optional[Dict[str, Any]] = None, h3_res6_override: Optional[Sequence[str]] = None,
        force_rebuild: bool = False, cache_layout: str = "legacy_v2",
        habitable_origins_parquet: Optional[Path] = None, lineage_hashes: Optional[Dict[str, str]] = None,
        scope_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        active_cfg = config_override if config_override is not None else self.config
        norm_scope = str(scope_filter).strip().lower() if scope_filter is not None else None
        if norm_scope is not None and norm_scope not in ("shared", "profile"):
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Invalid scope_filter={scope_filter!r}; expected 'shared', 'profile' or None."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        if not skip_health_check:
            TransitBaselineTool.check_valhalla_multimodal_health(active_cfg, check_http=True)
        toi_name, bbox = self.resolve_toi_bbox(active_cfg, toi_override=toi_override)
        if str(cache_layout).strip().lower() in ("h3_res6_v3", "pyramid"):
            all_v3 = self.resolve_active_isochrone_profiles(active_cfg, scope="v3")
            v3_profs = self.resolve_active_isochrone_profiles(active_cfg, modes_override=modes_override, scope="v3")
            if norm_scope is not None:
                v3_profs = [p for p in v3_profs if str(p["cache_scope"]) == norm_scope]
                if not v3_profs:
                    tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] No active v3 isochrone profiles match scope_filter={norm_scope!r} and modes_override={modes_override!r}."
                    logger.error(tagged_msg); raise ValueError(tagged_msg)
            if h3_res6_override:
                v3_req_tiles = sorted({str(t).strip().lower() for t in h3_res6_override if str(t).strip()})
            elif origins_parquet is not None:
                v3_req_tiles = sorted({
                    f"{h3_int.cell_to_parent(item[0], 6):x}"
                    for o_res in sorted({int(p["origin_res"]) for p in v3_profs})
                    for item in self.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet)
                })
            else:
                v3_req_tiles = compute_toi_required_h3_res6(active_cfg, toi_slug=toi_name)
            v3_transit_dt = "" if norm_scope == "shared" else str(resolve_active_gtfs_profile(active_cfg)["transit_reference_datetime"])
            return self.execute_pyramid_build(
                active_cfg, toi_name, v3_req_tiles, v3_profs, all_v3, v3_transit_dt, _polyfill_isochrone_chunk_worker,
                habitable_origins_parquet=habitable_origins_parquet, origins_parquet=origins_parquet,
                modes_override=modes_override, force_rebuild=force_rebuild, lineage_hashes=lineage_hashes,
                scope_filter=norm_scope,
            )
        if norm_scope is not None:
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] scope_filter={norm_scope!r} is only supported with cache_layout='h3_res6_v3' (got {cache_layout!r})."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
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
            skipped_by_mode, updated_tiles = self.run_pipelined_isochrone_tiles(
                active_cfg, cache_info, out_dir, tmp_chunks_dir, tiles_to_build, profiles,
                selected_modes, tiles_meta, pq_origins_by_tile, origins_parquet, modes_override,
                force_rebuild, is_all_modes, transit_dt, _polyfill_isochrone_chunk_worker,
            )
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
    parser.add_argument("--layout", type=str, default="legacy_v2", help="Cache layout ('legacy_v2' or 'h3_res6_v3').")
    parser.add_argument("--scope-filter", type=str, choices=("shared", "profile"), default=None, help="Optional v3 pyramid scope filter ('shared' or 'profile').")
    parser.add_argument("--habitable-origins-parquet", type=Path, default=None, help="Optional Overture v3 ov_origins_res11.parquet habitable mask.")
    parser.add_argument("--force-rebuild", action="store_true", help="Force full rebuild of target H3 Res 6 tiles.")
    parser.add_argument("--skip-health-check", action="store_true", help="Skip live Valhalla multimodal health guard.")
    cli_args = parser.parse_args()
    h3_ov = [t.strip() for t in cli_args.h3_res6.split(",") if t.strip()] if cli_args.h3_res6 else None
    ValhallaIsochronesTool(config=CONFIG).execute(
        toi_override=cli_args.toi, modes_override=cli_args.modes, origins_parquet=cli_args.origins_parquet,
        skip_health_check=bool(cli_args.skip_health_check), h3_res6_override=h3_ov, force_rebuild=bool(cli_args.force_rebuild),
        cache_layout=str(cli_args.layout), habitable_origins_parquet=cli_args.habitable_origins_parquet,
        scope_filter=cli_args.scope_filter,
    )
