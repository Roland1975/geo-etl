# tools/build_valhalla_isochrones.py

import argparse
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
import logging
import multiprocessing
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import h3.api.basic_int as h3_int
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG
from core.udfs.udfs_polyfill_flat import polyfill_wkb_to_flat_arrow_table
from core.utils.execution.exec_batch_runner import get_thread_valhalla_session
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from tools.base_tool import BaseCLITool
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.build_valhalla_isochrones import IsoExporterMixin, IsoFetcherMixin, IsoOriginsMixin

logger = logging.getLogger(__name__)


def _polyfill_isochrone_chunk_worker(
    wkb_rows: Sequence[Tuple[int, str, int, bytes]],
    succeeded_origins: Sequence[int],
    mode: str,
    origin_res: int,
    target_res: int,
    min_contour_min: int,
    chunk_path_str: str,
    row_group_size: int,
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
        for orig_c, tgt_c, cont_v in zip(
            flat.column("origin_h3_cell").to_pylist(),
            flat.column("isochrone_h3_cell").to_pylist(),
            flat.column("contour").to_pylist(),
        ):
            key, cv = (int(orig_c), int(tgt_c)), int(cont_v)
            prev = min_by_pair.get(key)
            if prev is None or cv < prev:
                min_by_pair[key] = cv

    mc = int(min_contour_min)
    for orig_c in succeeded_origins:
        oi = int(orig_c)
        targets = (oi,) if origin_res == 9 else tuple(int(c) for c in h3_int.cell_to_children(oi, 9))
        for ti in targets:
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
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-48] Offline Valhalla H3 Res 9 isochrone generator CLI."""

    def execute(
        self,
        toi_override: Optional[str] = None,
        modes_override: Optional[str] = None,
        origins_parquet: Optional[Path] = None,
        skip_health_check: bool = False,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        active_cfg = config_override if config_override is not None else self.config
        if not skip_health_check:
            TransitBaselineTool.check_valhalla_multimodal_health(active_cfg, check_http=True)

        toi_name, bbox = self.resolve_toi_bbox(active_cfg, toi_override=toi_override)
        profiles = self.resolve_active_isochrone_profiles(active_cfg, modes_override=modes_override)
        cache_info = resolve_valhalla_cache_paths(active_cfg)
        out_path: Path = cache_info["isochrones_res9_path"]
        api_urls = [str(u).rstrip("/") for u in active_cfg["global.valhalla_isochrone_api_urls"]]
        http_workers = int(active_cfg["global.valhalla_isochrone_http_workers"])
        polyfill_workers = int(active_cfg["global.valhalla_isochrone_polyfill_workers"])
        timeout_sec = int(active_cfg["global.valhalla_isochrone_timeout_sec"])
        chunk_size = max(1, int(active_cfg["global.valhalla_isochrone_chunk_size"]))
        rg_size = int(active_cfg["global.parquet_row_group_size"])
        ref_d = str(active_cfg["global.transit_reference_date"]).strip().strip('"').strip("'")
        ref_t = str(active_cfg["global.transit_reference_time"]).strip().strip('"').strip("'")
        transit_dt = f"{ref_d}T{ref_t}"

        tmp_chunks_dir: Path = cache_info["cache_dir"] / f".iso_chunks_{os.getpid()}"
        shutil.rmtree(tmp_chunks_dir, ignore_errors=True)
        tmp_chunks_dir.mkdir(parents=True, exist_ok=True)
        try:
            origins_by_res: Dict[int, List[Tuple[int, float, float]]] = {}
            skipped_by_mode: Dict[str, int] = {}
            pending: Set[Future[int]] = set()
            max_inflight = max(2, polyfill_workers * 2)
            chunk_idx = 0
            try:
                with ProcessPoolExecutor(
                    max_workers=max(1, polyfill_workers), mp_context=multiprocessing.get_context("spawn")
                ) as pool:
                    for prof in profiles:
                        mode, o_res, t_res = str(prof["mode"]), int(prof["origin_res"]), int(prof["target_res"])
                        min_c = min(int(c) for c in prof["contours"])
                        if o_res not in origins_by_res:
                            origins_by_res[o_res] = self.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet)
                        orig_items = origins_by_res[o_res]
                        logger.info(
                            f"[REG-VAL-12] Mode={mode} (costing={prof['costing']}, origin_res={o_res}, "
                            f"contours={prof['contours']}): {len(orig_items):,} origins..."
                        )
                        mode_skipped = 0
                        for start in range(0, len(orig_items), chunk_size):
                            sub = orig_items[start : start + chunk_size]
                            wkb_rows, ok_origs, sk_400 = self.fetch_isochrone_wkb_chunk(
                                api_urls, sub, prof, transit_dt, timeout_sec, http_workers, start
                            )
                            mode_skipped += sk_400
                            if wkb_rows or ok_origs:
                                c_path = tmp_chunks_dir / f"chunk_{mode}_{chunk_idx:05d}.parquet"
                                chunk_idx += 1
                                pending.add(pool.submit(
                                    _polyfill_isochrone_chunk_worker,
                                    wkb_rows, ok_origs, mode, o_res, t_res, min_c, c_path.as_posix(), rg_size,
                                ))
                                while len(pending) >= max_inflight:
                                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                                    for fut in done:
                                        fut.result()
                        skipped_by_mode[mode] = mode_skipped
                    while pending:
                        done, pending = wait(pending, return_when=FIRST_COMPLETED)
                        for fut in done:
                            fut.result()
            except Exception as exc:
                for pf in pending:
                    pf.cancel()
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Isochrone build pipeline failed: {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc
            finally:
                get_thread_valhalla_session(close_all=True)

            selected_modes = [str(p["mode"]) for p in profiles]
            mode_stats = self.reduce_and_export_isochrones_atomic(
                active_cfg, tmp_chunks_dir, out_path, selected_modes, merge_existing=bool(modes_override)
            )
            min_tr_ratio = float(active_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
            ratio = self.verify_multimodal_gtfs_coverage(mode_stats, min_ratio=min_tr_ratio)
            elapsed_s = time.perf_counter() - t0
            summary = self.format_and_persist_manifest(cache_info, toi_name, mode_stats, out_path, elapsed_s)
            logger.info("\n" + summary)
            return {
                "toi": toi_name, "fingerprint": cache_info["fingerprint"], "output_path": out_path,
                "mode_stats": mode_stats, "skipped_400": skipped_by_mode,
                "transit_vs_pedestrian_ratio": ratio, "elapsed_s": round(elapsed_s, 2), "summary": summary,
            }
        finally:
            shutil.rmtree(tmp_chunks_dir, ignore_errors=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build offline Valhalla H3 Res 9 isochrones Parquet ZSTD.")
    parser.add_argument("--toi", type=str, default=None, help="TOI key (e.g. brussels, uccle_churchill).")
    parser.add_argument("--modes", type=str, default=None, help="Comma-separated modes subset (e.g. pedestrian,transit).")
    parser.add_argument("--origins-parquet", type=Path, default=None, help="Optional Parquet file supplying H3 origins.")
    parser.add_argument("--skip-health-check", action="store_true", help="Skip live Valhalla multimodal health guard.")
    cli_args = parser.parse_args()
    ValhallaIsochronesTool(config=CONFIG).execute(
        toi_override=cli_args.toi, modes_override=cli_args.modes,
        origins_parquet=cli_args.origins_parquet, skip_health_check=bool(cli_args.skip_health_check),
    )
