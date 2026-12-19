# core/mixins/infra_build_routing_pillars/mixin_infra_probes_and_manifest.py

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import json, logging, os, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import duckdb, pyarrow as pa, pyarrow.parquet as pq, requests

from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache import prune_valhalla_cache
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, write_valhalla_v3_manifests_atomic
from core.utils.utils_execution import ProgressTracker, get_thread_valhalla_session, heartbeat_monitor
from tools.export_infra_maps import export_infra_maps

logger = logging.getLogger(__name__)
_STAGE_ID = "infra_build_routing_pillars"
_PROBES_STAGE_ID = "infra_build_transit_probes"
_PROBES_SQL_PATH = Path("core/sql/infra_build_transit_probes/01_transit_probes_iso60.sql")
_PROBES_FINALIZE_MARKER = "-- [PROBES_FINALIZE_START]"
_PROBE_MAX_TT_SEC, _HUB_MIN_DIST_M, _STOP_ACCESS_GRID_M = 7200, 500.0, 3000.0
_OFFSET_WALK_MPS, _OFFSET_AUTO_MPS = 1.33, 9.70
_TRANSIT_WAIT_SEC, _TRANSIT_RAIL_MPS, _TRANSIT_BUS_MPS = 180.0, 6.5, 4.8
_TRANSIT_FB_WALK_SEC, _PROBE_FB_TT_SEC, _PROBE_FB_MIN_AUTO_M, _PROBE_ISO_MAX_MIN = 300.0, 900, 1000, 60


class InfraProbesAndManifestMixin:
    """
    [REG-VAL-06], [REG-VAL-07], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    INFRA Stage 50 Pass 4 (intrinsic iso_transit(60m) probes) & Pass 5 (atomic infra_manifest.json publication).
    """

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _probe_single_route_http(
        api_urls: Sequence[str], transit_dt: str, origin: Tuple[int, float, float], hub: Tuple[int, float, float],
        need_auto: bool, need_tc: bool, timeout_s: int, auto_mps: float, fb_min_auto_m: int, batch_idx: int,
    ) -> Tuple[int, int, int, int, int]:
        """[REG-VAL-06] [REG-VAL-09] [GLOBAL-ARC-25] Calls Valhalla /route (auto only on macro miss, multimodal only if iso60)."""
        urls = [str(u).strip().rstrip("/") for u in api_urls if str(u).strip()]
        if not urls:
            logger.error("[REG-VAL-06] [GLOBAL-ARC-25] Empty valhalla_api_urls list for Stage 50 transit probes.")
            raise ValueError("[REG-VAL-06] [GLOBAL-ARC-25] Empty valhalla_api_urls list for Stage 50 transit probes.")
        p_res9, o_lon, o_lat = origin
        hub_r11, h_lon, h_lat = hub
        if not need_auto and not need_tc:
            return (p_res9, hub_r11, 0, 0, 0)
        req_timeout, session = (min(5, int(timeout_s)), int(timeout_s)), get_thread_valhalla_session(4)
        locs = [{"lat": float(o_lat), "lon": float(o_lon)}, {"lat": float(h_lat), "lon": float(h_lon)}]
        t_auto, d_auto_m, t_tc = 0, 0, 0
        rem_auto, rem_tc = need_auto, need_tc
        for attempt in range(len(urls)):
            url = urls[(batch_idx + attempt) % len(urls)]
            r_auto: Any = None; r_tc: Any = None
            try:
                if rem_auto:
                    r_auto = session.post(f"{url}/route", json={"locations": locs, "costing": "auto"}, timeout=req_timeout)
                    if r_auto.status_code >= 500:
                        logger.warning(f"[REG-VAL-06] Stage 50 /route auto HTTP {r_auto.status_code} on {url} (attempt {attempt + 1}/{len(urls)})")
                        continue
                    if r_auto.status_code == 200:
                        j_a = r_auto.json()
                        if not isinstance(j_a, dict): raise ValueError(f"[REG-VAL-06] Non-dict auto /route JSON payload: {type(j_a).__name__}")
                        s_a = j_a.get("trip", {}).get("summary", {})
                        t_auto = int(round(float(s_a.get("time", 0) or 0)))
                        if t_auto > 0:
                            d_auto_m = int(round(float(s_a.get("length", 0.0) or 0.0) * 1000.0)) or max(int(fb_min_auto_m), int(round(t_auto * float(auto_mps))))
                    rem_auto = False
                if rem_tc:
                    r_tc = session.post(f"{url}/route", json={"locations": locs, "costing": "multimodal", "date_time": {"type": 1, "value": transit_dt}}, timeout=req_timeout)
                    if r_tc.status_code >= 500:
                        logger.warning(f"[REG-VAL-06] Stage 50 /route multimodal HTTP {r_tc.status_code} on {url} (attempt {attempt + 1}/{len(urls)})")
                        continue
                    if r_tc.status_code == 200:
                        j_t = r_tc.json()
                        if not isinstance(j_t, dict): raise ValueError(f"[REG-VAL-06] Non-dict multimodal /route JSON payload: {type(j_t).__name__}")
                        t_tc = int(round(float(j_t.get("trip", {}).get("summary", {}).get("time", 0) or 0)))
                    rem_tc = False
                return (p_res9, hub_r11, t_tc, t_auto, d_auto_m)
            except (requests.RequestException, ValueError) as exc:
                logger.warning(f"[REG-VAL-06] Stage 50 /route error on {url} (attempt {attempt + 1}/{len(urls)}): {exc}")
                continue
            finally:
                if r_auto is not None: r_auto.close()
                if r_tc is not None: r_tc.close()
        logger.warning(f"[REG-VAL-06] Stage 50 /route exhausted all {len(urls)} instance(s) for parent_res9={p_res9}.")
        return (p_res9, hub_r11, 0, 0, 0)

    def hydrate_wave_transit_iso60(self: Any, v3_paths: Dict[str, Any], wave_tiles: Sequence[str], target_tbl: str) -> Tuple[int, bool]:
        """[REG-VAL-06] [REG-VAL-11] [GLOBAL-ARC-45] Loads iso_transit(<=60m) (origin_r9, target_r9) pairs for wave_tiles."""
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE {target_tbl} (origin_r9 BIGINT, target_r9 BIGINT)")
        tr_dir = Path(v3_paths["transit_isochrones_dir"])
        if not wave_tiles or not tr_dir.is_dir(): return 0, False
        pq_expr, _ = resolve_partition_parquet_expr(tr_dir, required_tiles=wave_tiles)
        if pq_expr is None: return 0, False
        cols = set(self.get_relation_columns(pq_expr))
        tgt_col = "target_h3" if "target_h3" in cols else "target_res9"
        tgt_res_cond = " AND target_res = 9" if "target_res" in cols else ""
        self.conn.execute(f"INSERT INTO {target_tbl} SELECT DISTINCT origin_h3::BIGINT AS origin_r9, {tgt_col}::BIGINT AS target_r9 FROM {pq_expr} WHERE mode = 'transit' AND origin_res = 9{tgt_res_cond} AND min_contour_min <= {_PROBE_ISO_MAX_MIN}")
        cnt = self.conn.execute(f"SELECT COUNT(*) FROM {target_tbl}").fetchone()
        return (int(cnt[0]) if cnt else 0), True

    def compile_transit_probes_waves(
        self: Any, v3_paths: Dict[str, Any], req_tiles: Sequence[str], lineage_hashes: Dict[str, str],
        out_targets_0d_table: str, empty_mode: bool = False, probes_sql_path: Optional[Path] = None,
        rendered_sql: Optional[str] = None, stage_id: str = _PROBES_STAGE_ID,
    ) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], List[Path]]:
        """[REG-VAL-06] [REG-VAL-11] [GLOBAL-ARC-43] [GLOBAL-ARC-50] Compiles profile-scoped H3 Res 6 transit_probes_res9_cache."""
        c, out_dir = self.config, Path(v3_paths["transit_probes_res9_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        cfg_sid = stage_id if f"{stage_id}.h3_res6_wave_size" in c else _STAGE_ID
        fr_k = f"{cfg_sid}.force_rebuild_transit_probes" if f"{cfg_sid}.force_rebuild_transit_probes" in c else f"{_STAGE_ID}.force_rebuild_pillars"
        gtfs_hash, force_rebuild = str(v3_paths["gtfs_bundle_hash"]), bool(c[fr_k])
        wave_size, rg_size = max(1, int(c[f"{cfg_sid}.h3_res6_wave_size"])), int(c["global.parquet_row_group_size"])
        max_tt, contract = min(int(c["global.valhalla_max_stored_tt_sec"]), _PROBE_MAX_TT_SEC), ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()
        self.conn.execute(_H3_PARENT_MACRO_SQL)
        prev_tiles: Dict[str, Any] = {}
        pm_p = Path(v3_paths["profile_manifest_path"])
        if not empty_mode and pm_p.is_file():
            try:
                raw_pm = json.loads(pm_p.read_text(encoding="utf-8"))
                pt = raw_pm.get("tables", {}).get("transit_probes_res9_cache", {}).get("tiles") if isinstance(raw_pm, dict) else None
                if isinstance(pt, dict): prev_tiles = pt
            except (OSError, ValueError) as exc:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable v3 profile manifest {pm_p}: {exc}")
        disk_parts = list_h3_res6_partitions(out_dir)
        active_r6_set: Set[str] = set()
        if not empty_mode:
            self.load_cfg_csv_to_temp_table("global.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_36")
            active_r6_set = {f"{int(r[0]):x}" for r in self.conn.execute("SELECT DISTINCT h3_res6 FROM tmp_infra_all_origins WHERE h3_res6 > 0").fetchall() if r[0]}
        tiles_upd: Dict[str, Dict[str, Any]] = {}; validated_paths: List[Path] = []; to_compute: List[str] = []
        skipped_cnt, sentinel_cnt, tot_reqs, tot_auto_reused, tot_iso_short = 0, 0, 0, 0, 0
        empty_sel = "SELECT CAST(NULL AS BIGINT) AS parent_res9, CAST(NULL AS BIGINT) AS hub_res11, CAST(NULL AS SMALLINT) AS tt_transit_hub_s, CAST(NULL AS SMALLINT) AS tt_auto_hub_s, CAST(NULL AS DOUBLE) AS tc_vs_car_ratio, CAST(NULL AS INTEGER) AS d_auto_m WHERE FALSE"
        for t_hex in req_tiles:
            pm = prev_tiles.get(t_hex)
            if (not empty_mode and not force_rebuild and isinstance(pm, dict) and pm.get("status") == "complete"
                    and pm.get("overture_origins_hash") == lineage_hashes["overture_origins_hash"]
                    and pm.get("overture_targets_hash") == lineage_hashes["overture_targets_hash"]
                    and pm.get("routing_cfg_hash") == lineage_hashes["routing_cfg_hash"]
                    and t_hex in disk_parts and disk_parts[t_hex].is_file()):
                skipped_cnt += 1; validated_paths.append(disk_parts[t_hex])
                if bool(pm.get("sentinel")) or int(pm.get("rows", 0)) == 0: sentinel_cnt += 1
                continue
            if empty_mode or t_hex not in active_r6_set:
                tp = out_dir / format_h3_res6_v3_partition_filename(t_hex, "transit_probes_res9", gtfs_hash)
                tmp_p = tp.parent / f".{tp.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
                with valhalla_cache_write_lock(Path(v3_paths["cache_dir"])):
                    try:
                        self.conn.execute(f"COPY ({empty_sel}) TO '{tmp_p.as_posix().replace(chr(39), chr(39)*2)}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})")
                        ParquetContractValidator.validate_file(self.conn, tmp_p, contract, require_misc=False, rule_tag="[REG-VAL-11]")
                        os.replace(tmp_p, tp)
                    except Exception as exc:
                        tmp_p.unlink(missing_ok=True)
                        logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic sentinel probe write failed for {tp.name}: {exc}")
                        raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic sentinel probe write failed for {tp.name}: {exc}") from exc
                tiles_upd[t_hex] = {"status": "complete", "rows": 0, "size_bytes": int(tp.stat().st_size), "sentinel": True, "filename": tp.name, **lineage_hashes, "updated_at_utc": datetime.now(timezone.utc).isoformat()}
                validated_paths.append(tp); sentinel_cnt += 1
                continue
            to_compute.append(t_hex)
        if to_compute:
            api_urls, timeout_s = [str(u) for u in c[f"{cfg_sid}.valhalla_api_urls"]], int(c[f"{cfg_sid}.valhalla_timeout_sec"])
            io_workers = max(1, min(int(c[f"{cfg_sid}.valhalla_io_workers"]), int(c["global.io_max_workers"])))
            inflight_mult, transit_dt = int(c["global.valhalla_max_inflight_multiplier"]), str(resolve_active_gtfs_profile(c)["transit_reference_datetime"])
            sql_rendered = rendered_sql if rendered_sql is not None else self.render_sql(
                (probes_sql_path or _PROBES_SQL_PATH).read_text(encoding="utf-8"),
                point_fallback_buffer_m=_HUB_MIN_DIST_M, out_targets_0d_table=out_targets_0d_table, stop_access_grid_m=_STOP_ACCESS_GRID_M,
                offset_walk_mps=_OFFSET_WALK_MPS, offset_auto_mps=_OFFSET_AUTO_MPS, transit_fallback_walk_sec=_TRANSIT_FB_WALK_SEC,
                transit_wait_penalty_sec=_TRANSIT_WAIT_SEC, transit_tram_rail_speed_mps=_TRANSIT_RAIL_MPS, transit_bus_speed_mps=_TRANSIT_BUS_MPS,
                probe_fallback_tt_sec=_PROBE_FB_TT_SEC, max_stored_tt_sec=max_tt,
            )
            sql_phase_a, sql_phase_b = sql_rendered.split(_PROBES_FINALIZE_MARKER, 1)
            mc_dir, waves = Path(v3_paths["macro_edges_res9_dir"]), [to_compute[i : i + wave_size] for i in range(0, len(to_compute), wave_size)]
            for w_idx, w_tiles in enumerate(waves):
                try:
                    w_ints = [int(t, 16) for t in w_tiles]
                    self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_infra_wave_origins AS SELECT * FROM tmp_infra_all_origins WHERE h3_res6 IN ({', '.join(str(x) for x in w_ints)})")
                    InfraProbesAndManifestMixin.hydrate_wave_transit_iso60(self, v3_paths, w_tiles, "tmp_infra_probe_iso_tc60")
                    mc_expr, _ = resolve_partition_parquet_expr(mc_dir, required_tiles=w_tiles) if mc_dir.is_dir() else (None, [])
                    self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_infra_wave_macro_auto AS SELECT parent_res9::BIGINT AS parent_res9, target_res11::BIGINT AS target_res11, travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m FROM {mc_expr} WHERE mode = 'auto' AND travel_time_sec > 0" if mc_expr else "CREATE OR REPLACE TEMP TABLE tmp_infra_wave_macro_auto (parent_res9 BIGINT, target_res11 BIGINT, travel_time_sec SMALLINT, network_dist_m INTEGER)")
                    self.conn.execute(sql_phase_a)
                    plan_rows = self.conn.execute("SELECT parent_res9, lon, lat, hub_res11, hub_lon, hub_lat, macro_tt_auto_s, hub_in_iso_tc60 FROM tmp_infra_probe_plan ORDER BY parent_res9 ASC").fetchall()
                    http_tasks: List[Tuple[Tuple[int, float, float], Tuple[int, float, float], bool, bool]] = []
                    for pr9, olon, olat, hr11, hlon, hlat, m_auto, in_iso in plan_rows:
                        if int(hr11) <= 0: continue
                        need_auto, need_tc = int(m_auto) <= 0, bool(in_iso)
                        if not need_auto: tot_auto_reused += 1
                        if not need_tc: tot_iso_short += 1
                        if need_auto or need_tc:
                            http_tasks.append(((int(pr9), float(olon), float(olat)), (int(hr11), float(hlon), float(hlat)), need_auto, need_tc))
                            tot_reqs += (1 if need_auto else 0) + (1 if need_tc else 0)
                    http_res_rows: List[Tuple[int, int, int, int, int]] = []
                    if http_tasks:
                        tracker = ProgressTracker(total=len(http_tasks), in_flight=min(io_workers, len(http_tasks)), unit="req")
                        with heartbeat_monitor(f"55.1 Probes wave {w_idx + 1}/{len(waves)} ({len(w_tiles)} r6)", cfg_sid, tracker=tracker):
                            pending: Set[Any] = set(); task_iter, max_inflight = iter(enumerate(http_tasks)), io_workers * inflight_mult
                            pool, aborted = ThreadPoolExecutor(max_workers=io_workers), False
                            try:
                                while True:
                                    while len(pending) < max_inflight:
                                        nxt = next(task_iter, None)
                                        if nxt is None: break
                                        idx, (orig_t, hub_t, n_au, n_tc) = nxt
                                        pending.add(pool.submit(InfraProbesAndManifestMixin._probe_single_route_http, api_urls, transit_dt, orig_t, hub_t, n_au, n_tc, timeout_s, _OFFSET_AUTO_MPS, _PROBE_FB_MIN_AUTO_M, idx))
                                    if not pending: break
                                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                                    for fut in done: http_res_rows.append(fut.result()); tracker.step(1)
                            except Exception as exc:
                                aborted = True
                                for pf in pending: pf.cancel()
                                pool.shutdown(wait=False, cancel_futures=True)
                                logger.error(f"[GLOBAL-ARC-27] [REG-VAL-06] Stage 50 probe worker failure: {exc}")
                                raise RuntimeError(f"[GLOBAL-ARC-27] [REG-VAL-06] Stage 50 probe worker failure: {exc}") from exc
                            finally:
                                try:
                                    if not aborted: pool.shutdown(wait=True)
                                finally: get_thread_valhalla_session(close_all=True)
                    pa_http = pa.Table.from_pydict({"parent_res9": pa.array([r[0] for r in http_res_rows], type=pa.int64()), "hub_res11": pa.array([r[1] for r in http_res_rows], type=pa.int64()), "http_tc_s": pa.array([r[2] for r in http_res_rows], type=pa.int32()), "http_auto_s": pa.array([r[3] for r in http_res_rows], type=pa.int32()), "http_d_auto_m": pa.array([r[4] for r in http_res_rows], type=pa.int32())})
                    self.conn.register("v_stage50_probe_http", pa_http)
                    try: self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_infra_probe_http_res AS SELECT * FROM v_stage50_probe_http")
                    finally: self.conn.unregister("v_stage50_probe_http")
                    self.conn.execute(sql_phase_b)
                    for t_hex in w_tiles:
                        tp = out_dir / format_h3_res6_v3_partition_filename(t_hex, "transit_probes_res9", gtfs_hash)
                        tmp_p = tp.parent / f".{tp.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
                        sel_tile = f"SELECT parent_res9, hub_res11, tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio, d_auto_m FROM tmp_infra_wave_probes_final WHERE h3_to_parent_macro(parent_res9, 6) = {int(t_hex, 16)} ORDER BY parent_res9 ASC, hub_res11 ASC"
                        with valhalla_cache_write_lock(Path(v3_paths["cache_dir"])):
                            try:
                                self.conn.execute(f"COPY ({sel_tile}) TO '{tmp_p.as_posix().replace(chr(39), chr(39)*2)}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})")
                                ParquetContractValidator.validate_file(self.conn, tmp_p, contract, require_misc=False, rule_tag="[REG-VAL-11]")
                                os.replace(tmp_p, tp)
                            except Exception as exc:
                                tmp_p.unlink(missing_ok=True)
                                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic probe tile export failed for {tp.name}: {exc}")
                                raise RuntimeError(f"[REG-VAL-11] [GLOBAL-ARC-27] Atomic probe tile export failed for {tp.name}: {exc}") from exc
                        n_r = int(pq.read_metadata(tp.as_posix()).num_rows)
                        if n_r == 0: sentinel_cnt += 1
                        tiles_upd[t_hex] = {"status": "complete", "rows": n_r, "size_bytes": int(tp.stat().st_size), "sentinel": bool(n_r == 0), "filename": tp.name, **lineage_hashes, "updated_at_utc": datetime.now(timezone.utc).isoformat()}
                        validated_paths.append(tp)
                finally:
                    self.conn.execute(
                        "DROP TABLE IF EXISTS tmp_infra_wave_origins; DROP TABLE IF EXISTS tmp_infra_probe_iso_tc60; "
                        "DROP TABLE IF EXISTS tmp_infra_wave_macro_auto; DROP TABLE IF EXISTS tmp_infra_probe_parents; "
                        "DROP TABLE IF EXISTS tmp_infra_probe_reps; DROP TABLE IF EXISTS tmp_infra_probe_plan; "
                        "DROP TABLE IF EXISTS tmp_infra_probe_http_res; DROP TABLE IF EXISTS tmp_infra_wave_probes_final"
                    )
        write_valhalla_v3_manifests_atomic(v3_paths, table_updates={"transit_probes_res9_cache": {"dir": "transit_probes_res9_cache", "tiles": tiles_upd, "http_reqs": tot_reqs, "macro_auto_reused": tot_auto_reused, "iso60_shortcircuited": tot_iso_short}}, lineage_hashes=lineage_hashes)
        final_parts = list_h3_res6_partitions(out_dir)
        non_empty = [final_parts[t] for t in req_tiles if t in final_parts and int(pq.read_metadata(final_parts[t].as_posix()).num_rows) > 0]
        max_tc_s, ext_cnt, med_rat = 0.0, 0, 0.0
        if non_empty:
            p_list = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in non_empty)
            agg = self.conn.execute(f"SELECT COALESCE(MAX(tt_transit_hub_s), 0)::DOUBLE, COALESCE(COUNT(*) FILTER (WHERE tc_vs_car_ratio > 50.0), 0)::BIGINT, COALESCE(MEDIAN(tc_vs_car_ratio), 0.0)::DOUBLE FROM read_parquet([{p_list}], hive_partitioning=false)").fetchone()
            if agg: max_tc_s, ext_cnt, med_rat = float(agg[0]), int(agg[1]), round(float(agg[2]), 2)
        stats: Dict[str, Any] = {"required_tiles": len(req_tiles), "complete_tiles": sum(1 for t in req_tiles if t in final_parts), "sentinels": sentinel_cnt, "skipped_tiles": skipped_cnt, "computed_tiles": len(to_compute), "http_reqs": tot_reqs, "macro_auto_reused": tot_auto_reused, "iso60_shortcircuited": tot_iso_short, "total_rows": sum(int(pq.read_metadata(final_parts[t].as_posix()).num_rows) for t in req_tiles if t in final_parts), "max_tt_transit_s": max_tc_s, "extreme_ratio_cnt": ext_cnt, "med_ratio": med_rat}
        return stats, tiles_upd, validated_paths

    def publish_stage50_infra_manifest(
        self: Any, v3_paths: Dict[str, Any], lineage_hashes: Dict[str, str], run_id: str,
        overture_release: str, overture_dataset: str, stage_id: str = _PROBES_STAGE_ID,
    ) -> Dict[str, Any]:
        """[REG-VAL-11] [GLOBAL-ARC-52] Publishes infra_manifest.json atomically with Overture/v3 lineage."""
        overture_lineage = {"overture_release": str(overture_release), "overture_dataset": str(overture_dataset), "overture_origins_hash": str(lineage_hashes["overture_origins_hash"]), "overture_targets_hash": str(lineage_hashes["overture_targets_hash"]), "routing_cfg_hash": str(lineage_hashes["routing_cfg_hash"])}
        mp = InfraBuildIsochronesRes9Processor.publish_infra_manifest_atomic(config=self.config, graph_hash=str(v3_paths["tiles_hash"]), toi_name=str(self.config["global.active_toi"]).strip().strip('"').strip("'"), run_id=run_id, overture_lineage=overture_lineage, v3_paths=v3_paths)
        maps_raw = str(self.config["global.infra_maps_dir"]).strip().strip('"').strip("'")
        maps_s = export_infra_maps(self.config) if (maps_raw and not (mp.is_absolute() and not Path(maps_raw).is_absolute())) else None
        prune_k = f"{_PROBES_STAGE_ID}.prune_obsolete_cache" if stage_id == _PROBES_STAGE_ID else "infra_build_isochrones_res9.prune_obsolete_cache"
        pruned_r = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config[prune_k]) else None
        return {"infra_manifest_path": mp.as_posix(), "infra_maps_dir": maps_s["maps_dir"].as_posix() if maps_s is not None else "skipped", "pruned_cache": pruned_r if pruned_r is not None else "skipped"}
