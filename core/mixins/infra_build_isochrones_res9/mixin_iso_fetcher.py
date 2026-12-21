# core/mixins/infra_build_isochrones_res9/mixin_iso_fetcher.py

from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timezone
import logging, multiprocessing, shutil
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Set, Tuple
import requests, shapely.geometry

from core.utils.execution.exec_batch_runner import get_thread_valhalla_session
from core.utils.utils_execution import ProgressTracker, format_h3_res6_partition_filename, format_h3_res6_v3_partition_filename, heartbeat_monitor, init_polyfill_worker_threads, spawn_thread_cap_env, terminate_spawn_pool_workers

logger = logging.getLogger(__name__)


class IsoFetcherMixin:
    """[REG-VAL-10], [REG-VAL-12], [GLOBAL-ARC-27], [GLOBAL-ARC-46] & [GLOBAL-ARC-48] Concurrent HTTP /isochrone fetcher & 3-stage tile pipeline mixin."""

    @staticmethod
    def build_isochrone_payload(lat: float, lon: float, profile: Dict[str, Any], transit_dt: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "locations": [{"lat": float(lat), "lon": float(lon)}], "costing": str(profile["costing"]),
            "contours": [{"time": int(c)} for c in profile["contours"]], "polygons": True,
            "denoise": float(profile["denoise"]), "generalize": float(profile["generalize"]),
            "costing_options": dict(profile["costing_options"]),
        }
        dt_type = int(profile["date_time_type"])
        if dt_type > 0:
            payload["date_time"] = {"type": dt_type, "value": transit_dt}
        return payload

    @classmethod
    def _fetch_single_origin_wkb(
        cls: Any, api_urls: Sequence[str], origin_item: Tuple[int, float, float],
        profile: Dict[str, Any], transit_dt: str, timeout_sec: int, req_idx: int,
    ) -> Tuple[List[Tuple[int, str, int, bytes]], bool, bool]:
        if not api_urls:
            raise ValueError("[REG-VAL-12] [GLOBAL-ARC-25] Empty api_urls list.")
        origin_h3, lat, lon = origin_item
        mode, n_urls = str(profile["mode"]), len(api_urls)
        payload = cls.build_isochrone_payload(lat, lon, profile, transit_dt)
        sess = get_thread_valhalla_session(pool_size=max(8, n_urls * 4))
        last_err = ""
        for attempt in range(n_urls):
            base_url = str(api_urls[(req_idx + attempt) % n_urls]).rstrip("/")
            try:
                resp = sess.post(f"{base_url}/isochrone", json=payload, timeout=(min(5, int(timeout_sec)), int(timeout_sec)))
            except requests.RequestException as exc:
                last_err = f"{base_url} request error: {exc}"
                continue
            try:
                if resp.status_code == 400:
                    return [], False, True
                if resp.status_code == 200:
                    data = resp.json()
                    features = data.get("features", []) if isinstance(data, dict) else []
                    rows: List[Tuple[int, str, int, bytes]] = []
                    for feat in features:
                        if not isinstance(feat, dict):
                            continue
                        geom_dict, props = feat.get("geometry"), feat.get("properties") or {}
                        contour_raw = props.get("contour")
                        if not geom_dict or contour_raw is None:
                            continue
                        geom = shapely.geometry.shape(geom_dict)
                        if not geom.is_empty:
                            rows.append((origin_h3, mode, int(round(float(contour_raw))), geom.wkb))
                    return rows, True, False
                last_err = f"{base_url} HTTP {resp.status_code}: {str(resp.text)[:200]}"
            finally:
                resp.close()
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Valhalla /isochrone failed on all {n_urls} instance(s) for origin={origin_h3} mode={mode}: {last_err}"
        logger.error(tagged_msg)
        raise RuntimeError(tagged_msg)

    @classmethod
    def fetch_isochrone_wkb_chunk(
        cls: Any, api_urls: Sequence[str], origin_chunk: Sequence[Tuple[int, float, float]],
        profile: Dict[str, Any], transit_dt: str, timeout_sec: int, http_workers: int,
        base_idx: int, http_pool: Optional[ThreadPoolExecutor] = None,
    ) -> Tuple[List[Tuple[int, str, int, bytes]], List[int], int]:
        if not origin_chunk:
            return [], [], 0
        wkb_rows: List[Tuple[int, str, int, bytes]] = []
        succeeded_origins: List[int] = []
        skipped_400, own_pool, aborted = 0, http_pool is None, False
        pool: ThreadPoolExecutor = http_pool if http_pool is not None else ThreadPoolExecutor(max_workers=max(1, min(int(http_workers), len(origin_chunk))))
        try:
            futs = {pool.submit(cls._fetch_single_origin_wkb, api_urls, item, profile, transit_dt, timeout_sec, base_idx + offset): item[0] for offset, item in enumerate(origin_chunk)}
            for fut in as_completed(futs):
                orig_id = futs[fut]
                try:
                    rows, ok, was_400 = fut.result()
                except Exception as exc:
                    aborted = True
                    for pending in futs:
                        pending.cancel()
                    if own_pool:
                        pool.shutdown(wait=False, cancel_futures=True)
                    tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] /isochrone chunk failed at origin={orig_id}: {exc}"
                    logger.error(tagged_msg)
                    raise RuntimeError(tagged_msg) from exc
                if was_400:
                    skipped_400 += 1
                elif ok:
                    succeeded_origins.append(orig_id)
                    wkb_rows.extend(rows)
        finally:
            if own_pool:
                try:
                    if not aborted:
                        pool.shutdown(wait=True)
                finally:
                    get_thread_valhalla_session(close_all=True)
        return wkb_rows, succeeded_origins, skipped_400

    def run_pipelined_isochrone_tiles(
        self: Any, active_cfg: Dict[str, Any], cache_info: Dict[str, Any], out_dir: Path, tmp_chunks_dir: Path,
        tiles_to_build: Sequence[str], profiles: Sequence[Dict[str, Any]], selected_modes: Sequence[str],
        tiles_meta: Dict[str, Any], pq_origins_by_tile: Dict[str, Dict[int, List[Tuple[int, float, float]]]],
        origins_parquet: Optional[Path], modes_override: Optional[str], force_rebuild: bool,
        is_all_modes: bool, transit_dt: str, polyfill_worker_fn: Callable[..., int],
    ) -> Tuple[Dict[str, int], Dict[str, Dict[str, Any]]]:
        api_urls = [str(u).rstrip("/") for u in active_cfg["global.valhalla_isochrone_api_urls"]]
        http_workers, polyfill_workers = int(active_cfg["global.valhalla_isochrone_http_workers"]), min(int(active_cfg["global.valhalla_isochrone_polyfill_workers"]), max(1, int(active_cfg["global.cpu_max_workers"])))
        timeout_sec, chunk_size = int(active_cfg["global.valhalla_isochrone_timeout_sec"]), max(1, int(active_cfg["global.valhalla_isochrone_chunk_size"]))
        tile_pipeline, rg_size = int(active_cfg["global.valhalla_isochrone_tile_pipeline"]), int(active_cfg["global.parquet_row_group_size"])
        if tile_pipeline < 1:
            raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid global.valhalla_isochrone_tile_pipeline={tile_pipeline} (expected >= 1).")
        skipped_by_mode: Dict[str, int] = {str(m): 0 for m in selected_modes}
        updated_tiles: Dict[str, Dict[str, Any]] = {}
        if not tiles_to_build:
            return skipped_by_mode, updated_tiles
        layout = str(cache_info["cache_layout"])
        is_v2, is_v3, gtfs_hash = layout == "h3_res6_v2", layout == "h3_res6_v3", str(cache_info["gtfs_bundle_hash"])
        key_field = "tier_id" if is_v3 else "mode"
        hab_pq, hab_idx = (cache_info["habitable_origins_parquet"] if "habitable_origins_parquet" in cache_info else None), (cache_info["habitable_origins_index"] if "habitable_origins_index" in cache_info else None)
        max_inflight, tile_idx, chunk_idx, aborted = max(2, polyfill_workers * 2), 0, 0, False
        n_tiles = len(tiles_to_build)
        is_transit = is_v3 and str(cache_info["active_partition_kind"]) == "isochrones_transit"
        ctx_id = "infra_build_transit_isochrones" if is_transit else "infra_build_isochrones_res9"
        sub_step = f"45.ISO transit ({n_tiles} r6)" if is_transit else (f"40.ISO shared ({n_tiles} r6)" if is_v3 else f"40.ISO legacy ({n_tiles} r6)")
        tracker = ProgressTracker(total=n_tiles, in_flight=min(tile_pipeline, n_tiles), unit="tile")
        max_fetch_per_tile = 2
        reduce_workers = 2 if tile_pipeline >= 2 else 1
        with spawn_thread_cap_env(), heartbeat_monitor(sub_step, ctx_id, tracker=tracker):
            http_pool, chunk_pool = ThreadPoolExecutor(max_workers=max(1, http_workers)), ThreadPoolExecutor(max_workers=max(1, tile_pipeline * max_fetch_per_tile))
            polyfill_pool = ProcessPoolExecutor(max_workers=max(1, polyfill_workers), mp_context=multiprocessing.get_context("spawn"), initializer=init_polyfill_worker_threads)
            reduce_pool = ThreadPoolExecutor(max_workers=reduce_workers)
            active_tiles: Dict[str, Dict[str, Any]] = {}
            ready_poly: Deque[Tuple[str, str, int, int, int, List[Tuple[int, str, int, bytes]], List[int]]] = deque()
            fetch_futs: Dict[Future[Any], Tuple[str, str, int, int, int]] = {}
            poly_futs: Dict[Future[int], str] = {}
            reduce_futs: Dict[Future[Dict[str, Any]], str] = {}
            try:
                while tile_idx < len(tiles_to_build) or active_tiles:
                    while tile_idx < len(tiles_to_build) and len(active_tiles) < tile_pipeline:
                        t_hex, cur_idx = tiles_to_build[tile_idx], tile_idx; tile_idx += 1
                        t_path = out_dir / (format_h3_res6_v3_partition_filename(t_hex, str(cache_info["active_partition_kind"]), str(cache_info["active_partition_hash"])) if is_v3 else (format_h3_res6_partition_filename(t_hex, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={t_hex}.parquet"))
                        t_dir = tmp_chunks_dir / t_hex; t_dir.mkdir(parents=True, exist_ok=True)
                        orig_by_key = ({str(p[key_field]): pq_origins_by_tile.get(t_hex, {}).get(int(p["origin_res"]), []) for p in profiles} if origins_parquet is not None else self.build_tile_missing_origins(t_hex, profiles, tile_path=t_path, force_rebuild=force_rebuild, replace_modes=bool(modes_override), habitable_origins_parquet=hab_pq, key_by_tier=is_v3, habitable_origins_index=hab_idx))
                        rem_chunks: Deque[Tuple[Dict[str, Any], int, List[Tuple[int, float, float]]]] = deque(
                            (prof, start + cur_idx, orig_items[start : start + chunk_size])
                            for prof in profiles for orig_items in (orig_by_key.get(str(prof[key_field]), []),) for start in range(0, len(orig_items), chunk_size)
                        )
                        active_tiles[t_hex] = {"tile_path": t_path, "chunks_dir": t_dir, "rem_chunks": rem_chunks, "fetch_inflight": 0, "ready_poly_cnt": 0, "poly_inflight": 0, "reducing": False}
                    for _ in range(max_fetch_per_tile):
                        for t_hex, st in active_tiles.items():
                            if st["fetch_inflight"] < max_fetch_per_tile and st["rem_chunks"] and (len(poly_futs) + len(ready_poly) < max_inflight):
                                prof, base_idx, items = st["rem_chunks"].popleft(); st["fetch_inflight"] += 1
                                fetch_futs[chunk_pool.submit(self.fetch_isochrone_wkb_chunk, api_urls, items, prof, transit_dt, timeout_sec, http_workers, base_idx, http_pool=http_pool)] = (t_hex, str(prof["mode"]), int(prof["origin_res"]), int(prof["target_res"]), min(int(c) for c in prof["contours"]))
                    while ready_poly and len(poly_futs) < max_inflight:
                        t_hex, mode, o_res, t_res, min_c, wkb_rows, ok_origs = ready_poly.popleft()
                        st = active_tiles[t_hex]
                        st["ready_poly_cnt"], st["poly_inflight"] = st["ready_poly_cnt"] - 1, st["poly_inflight"] + 1
                        c_path = st["chunks_dir"] / f"chunk_{mode}_{chunk_idx:05d}.parquet"; chunk_idx += 1
                        poly_futs[polyfill_pool.submit(polyfill_worker_fn, wkb_rows, ok_origs, mode, o_res, t_res, min_c, c_path.as_posix(), rg_size, *((True,) if is_v3 else ()))] = t_hex
                    for t_hex, st in active_tiles.items():
                        if not st["reducing"] and not st["rem_chunks"] and st["fetch_inflight"] == 0 and st["ready_poly_cnt"] == 0 and st["poly_inflight"] == 0:
                            st["reducing"] = True
                            merge_ex = (not force_rebuild) and st["tile_path"].is_file()
                            tier_keys = [(str(p["mode"]), int(p["origin_res"]), int(p["target_res"])) for p in profiles]
                            reduce_futs[reduce_pool.submit(self.reduce_and_export_pyramid_atomic, active_cfg, st["chunks_dir"], st["tile_path"], tier_keys, merge_existing=merge_ex, merge_same_tiers=merge_ex and (not bool(modes_override)), lock_dir=cache_info["cache_dir"]) if is_v3 else reduce_pool.submit(self.reduce_and_export_isochrones_atomic, active_cfg, st["chunks_dir"], st["tile_path"], selected_modes, merge_existing=merge_ex, merge_same_modes=merge_ex and (not bool(modes_override)), lock_dir=cache_info["cache_dir"])] = t_hex
                    all_futs: Set[Future[Any]] = set(fetch_futs) | set(poly_futs) | set(reduce_futs)
                    done, _ = wait(all_futs, return_when=FIRST_COMPLETED)
                    for fut in done:
                        if fut in fetch_futs:
                            t_hex, mode, o_res, t_res, min_c = fetch_futs.pop(fut)
                            active_tiles[t_hex]["fetch_inflight"] -= 1
                            wkb_rows, ok_origs, sk_400 = fut.result()
                            skipped_by_mode[mode] += sk_400
                            if wkb_rows or ok_origs:
                                ready_poly.append((t_hex, mode, o_res, t_res, min_c, wkb_rows, ok_origs)); active_tiles[t_hex]["ready_poly_cnt"] += 1
                        elif fut in poly_futs:
                            t_hex = poly_futs.pop(fut); fut.result(); active_tiles[t_hex]["poly_inflight"] -= 1
                        else:
                            t_hex = reduce_futs.pop(fut)
                            part_res, st = fut.result(), active_tiles.pop(t_hex)
                            shutil.rmtree(st["chunks_dir"], ignore_errors=True)
                            prev_st = tiles_meta.get(t_hex, {}).get("status") if isinstance(tiles_meta.get(t_hex), dict) else None
                            base_m: Dict[str, Any] = {"status": "complete" if (origins_parquet is None and (is_all_modes or prev_st == "complete")) else "partial", "rows": part_res["rows"], "size_bytes": part_res["size_bytes"], "origins_r8": part_res["origins_r8"], "origins_r9": part_res["origins_r9"], "updated_at_utc": datetime.now(timezone.utc).isoformat()}
                            updated_tiles[t_hex] = ({**base_m, "origins_r7": part_res["origins_r7"], "origins_r10": part_res["origins_r10"], "sentinel": part_res["rows"] == 0} if is_v3 else base_m)
                            tracker.step(1, in_flight=len(active_tiles))
            except Exception as exc:
                aborted = True
                for pf in (*fetch_futs, *poly_futs, *reduce_futs): pf.cancel()
                terminate_spawn_pool_workers(polyfill_pool)
                for p_obj in (reduce_pool, polyfill_pool, chunk_pool, http_pool):
                    p_obj.shutdown(wait=False, cancel_futures=True)
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Isochrone build pipeline failed: {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc
            finally:
                if not aborted:
                    for p_obj in (reduce_pool, polyfill_pool, chunk_pool, http_pool):
                        p_obj.shutdown(wait=True)
                get_thread_valhalla_session(close_all=True)
        return skipped_by_mode, updated_tiles
