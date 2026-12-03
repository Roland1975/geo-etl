# core/logic_probe_regional_macro_routes.py

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import logging, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import duckdb, pyarrow as pa, requests

from core.base_processor import BaseProcessor
from core.mixins.probe_regional_macro_routes import MacroRoutesAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker, call_valhalla_matrix_batch, coalesce_valhalla_r7_tasks, fetch_valhalla_block_batches,
    finalize_valhalla_edge_cache_view, get_thread_valhalla_session, heartbeat_monitor, log_perf, parse_pinned_res6_scope,
    resolve_active_gtfs_profile, resolve_valhalla_cache_paths, split_edge_cache_delta, split_probe_cache_delta,
    upsert_probe_cache_atomic, write_valhalla_cache_manifest, write_valhalla_chunk_parquet,
)
from core.utils.utils_geometry import load_perimeter_spec

logger = logging.getLogger(__name__)
_MACRO_SQL_DIR = Path("core/sql/probe_regional_macro_routes")

__all__ = ["ProbeRegionalMacroRoutesProcessor"]


class ProbeRegionalMacroRoutesProcessor(MacroRoutesAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-14],
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-39], [GLOBAL-ARC-43],
    [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Regional Macro K-NN Router (parent_res9 -> K macro targets) & Incremental Multimodal /route Prober.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_macro_edges_table: str, out_probes_table: str) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_macro_edges_table}; DROP TABLE IF EXISTS {out_probes_table}")
        self.create_empty_contract_relation(out_macro_edges_table, ParquetContractValidator.get_macro_edges_res9_contract(), is_view=False)
        self.create_empty_contract_relation(out_probes_table, ParquetContractValidator.get_transit_hub_probes_res9_contract(), is_view=False)

    @staticmethod
    def _call_valhalla_macro_batch(
        api_urls: Union[str, Sequence[str]], mode: str, sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]], timeout_sec: int, src_step: int, tgt_step: int,
        batch_idx: int = 0, include_unreachable: bool = False,
        negative_cache_error_codes: Optional[Sequence[int]] = None, max_eff_src_step: Optional[int] = None,
    ) -> List[Tuple[int, int, str, int, int]]:
        """1. Queries /sources_to_targets in Round-Robin across api_urls for regional macro targets."""
        return call_valhalla_matrix_batch(
            api_urls, mode, sources, targets, timeout_sec, src_step, tgt_step,
            batch_idx=batch_idx, skip_self_loop=False, include_unreachable=include_unreachable,
            negative_cache_error_codes=negative_cache_error_codes, max_eff_src_step=max_eff_src_step,
        )

    @staticmethod
    def _probe_single_parent_route(
        api_url: Union[str, Sequence[str]], transit_dt: str, origin: Tuple[int, float, float],
        hub_lat: float, hub_lon: float, timeout_sec: int, offset_auto_speed_mps: float,
        fallback_min_auto_dist_m: int, include_unreachable: bool = False,
        batch_idx: int = 0,
    ) -> Optional[Tuple[int, int, int, float, int]]:
        """1. Probes /route in auto and multimodal with Dual-Valhalla failover and deterministic resp.close()."""
        raw_urls = [api_url] if isinstance(api_url, str) else list(api_url)
        urls = [str(u).strip().rstrip("/") for u in raw_urls if str(u).strip()]
        if not urls:
            raise ValueError("[REG-VAL-05] [GLOBAL-ARC-25] Empty valhalla_api_urls list.")
        p_res9, lon, lat = origin
        req_timeout = (min(5, timeout_sec), timeout_sec)
        session = get_thread_valhalla_session(4)
        locs = [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}]
        for attempt in range(len(urls)):
            url = urls[(batch_idx + attempt) % len(urls)]
            r_auto: Any = None; r_tc: Any = None
            try:
                r_auto = session.post(f"{url}/route", json={"locations": locs, "costing": "auto"}, timeout=req_timeout)
                if r_auto.status_code >= 500:
                    logger.warning(f"[REG-VAL-05] Valhalla /route auto HTTP {r_auto.status_code} on {url} (attempt {attempt + 1}/{len(urls)})")
                    continue
                r_tc = session.post(f"{url}/route", json={"locations": locs, "costing": "multimodal", "date_time": {"type": 1, "value": transit_dt}}, timeout=req_timeout)
                if r_tc.status_code >= 500:
                    logger.warning(f"[REG-VAL-05] Valhalla /route multimodal HTTP {r_tc.status_code} on {url} (attempt {attempt + 1}/{len(urls)})")
                    continue
                if r_auto.status_code == 200:
                    j_auto = r_auto.json()
                    if not isinstance(j_auto, dict): raise ValueError(f"[REG-VAL-05] Non-dict auto /route JSON payload: {type(j_auto).__name__}")
                    s_auto = j_auto.get("trip", {}).get("summary", {})
                    t_auto = int(round(float(s_auto.get("time", 0) or 0)))
                    d_auto_m = int(round(float(s_auto.get("length", 0.0) or 0.0) * 1000.0)) or max(int(fallback_min_auto_dist_m), int(round(t_auto * offset_auto_speed_mps)))
                    t_tc = 0
                    if r_tc.status_code == 200:
                        j_tc = r_tc.json()
                        if not isinstance(j_tc, dict): raise ValueError(f"[REG-VAL-05] Non-dict multimodal /route JSON payload: {type(j_tc).__name__}")
                        t_tc = int(round(float(j_tc.get("trip", {}).get("summary", {}).get("time", 0) or 0)))
                    return (p_res9, t_tc, t_auto, round(t_tc / float(t_auto), 2) if t_tc > 0 else 0.0, d_auto_m) if t_auto > 0 else None
                if include_unreachable and r_auto.status_code == 400:
                    return (p_res9, -1, -1, 0.0, -1)
                return None
            except (requests.RequestException, ValueError) as exc:
                logger.warning(f"[REG-VAL-05] Valhalla /route error on {url} (attempt {attempt + 1}/{len(urls)}): {exc}")
                continue
            finally:
                if r_auto is not None: r_auto.close()
                if r_tc is not None: r_tc.close()
        logger.warning(f"[REG-VAL-05] Valhalla /route exhausted all {len(urls)} instance(s) for parent_res9={p_res9}.")
        return None

    def _prepare_macro_blocks(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], skip_py_fetch: bool = False,
    ) -> Tuple[List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]], List[Tuple[int, float, float]]]:
        """1. Prepares parent_res9 anchors and K-NN macro targets per h3_res8 block."""
        self.get_routing_tuples_36_cfg()
        self.load_cfg_csv_to_temp_table("build_road_magnets_res12.road_magnets_cfg_csv", "tmp_cfg_road_magnets_36")
        self.load_cfg_csv_to_temp_table("probe_regional_macro_routes.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_36")
        if not origins_res11_expr or not self.get_relation_columns(origins_res11_expr):
            return [], []
        t0d_s, t1d_s, t2d_s1, t2d_sn = [
            self.ensure_relation_or_empty(e, n, c) for e, n, c in (
                (targets_0d_expr, "tmp_empty_36_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract()),
                (targets_1d_expr, "tmp_empty_36_t1d", ParquetContractValidator.get_targets_1d_line_res11_contract()),
                (targets_2d_s1_expr, "tmp_empty_36_t2d_s1", ParquetContractValidator.get_targets_2d_single_street_contract()),
                (targets_2d_sn_expr, "tmp_empty_36_t2d_sn", ParquetContractValidator.get_targets_2d_multi_street_contract()),
            )
        ]
        max_walk_m, max_bike_m, wave_sz = (
            float(self.config["probe_regional_macro_routes.max_walk_euclid_m"]),
            float(self.config["probe_regional_macro_routes.max_bike_euclid_m"]),
            int(self.config["probe_regional_macro_routes.block_res8_wave_size"]),
        )
        if wave_sz < 1: raise ValueError(f"[GLOBAL-ARC-25] [REG-VAL-05] block_res8_wave_size must be >= 1, got {wave_sz}.")
        s1 = (_MACRO_SQL_DIR / "01_macro_parents_and_targets.sql").read_text(encoding="utf-8")
        s1_rendered = self.render_sql(s1, origins_res11_expr=origins_res11_expr, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s, targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, max_walk_d2=max_walk_m * max_walk_m, max_bike_d2=max_bike_m * max_bike_m)
        s1_stmts = [st.strip() for st in s1_rendered.split(";") if st.strip()]
        for st in s1_stmts[:4]: self.conn.execute(st)
        parent_origins = [(int(r[0]), float(r[1]), float(r[2])) for r in self.conn.execute("SELECT parent_res9, lon, lat FROM tmp_macro_sampled_parents ORDER BY parent_res9").fetchall()]
        if not parent_origins: return [], []
        b8_waves = self.conn.execute(
            f"WITH o AS (SELECT block_res8, ((row_number() OVER (ORDER BY block_res8 ASC) - 1) // {wave_sz})::BIGINT AS wid "
            "FROM (SELECT DISTINCT block_res8 FROM tmp_macro_sampled_parents)) "
            "SELECT MIN(block_res8), MAX(block_res8) FROM o GROUP BY wid ORDER BY wid ASC"
        ).fetchall()
        tgts_sel = s1_stmts[4].split(" AS\n", 1)[1]
        for w_idx, (b8_lo, b8_hi) in enumerate(b8_waves):
            w_sql = self.render_sql(tgts_sel, b8_lo=int(b8_lo), b8_hi=int(b8_hi))
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_macro_tgts_flat AS {w_sql}" if w_idx == 0 else f"INSERT INTO tmp_macro_tgts_flat {w_sql}")
        if skip_py_fetch: return [], parent_origins
        return fetch_valhalla_block_batches(self.conn, "tmp_macro_srcs_flat", "parent_res9", "tmp_macro_tgts_flat"), parent_origins

    def process_regional_macro_routes(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], out_macro_edges_table: str,
        out_probes_table: str, reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes K-NN macro Valhalla matrix routing, incremental multimodal /route probes, and ASCII audit."""
        c = self.config
        use_cache = bool(c["probe_regional_macro_routes.use_valhalla_cache"])
        t0 = time.time()
        with heartbeat_monitor("36.1 Prepare H3 Res 9 Parent Anchors & K-NN Macro Targets", "probe_regional_macro_routes"):
            batches, parent_origins = self._prepare_macro_blocks(origins_res11_expr, targets_0d_expr, targets_1d_expr, targets_2d_s1_expr, targets_2d_sn_expr, skip_py_fetch=use_cache)
        t0 = log_perf("36.1 Prepare H3 Res 9 Parent Anchors & K-NN Macro Targets", t0, "probe_regional_macro_routes", conn=self.conn)
        if not parent_origins:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in probe_regional_macro_routes.")
            self._create_all_empty_outputs(out_macro_edges_table, out_probes_table)
            return []

        api_urls = [str(u) for u in c["probe_regional_macro_routes.valhalla_api_urls"]]
        timeout_s, src_step, tgt_step, max_eff_src = int(c["probe_regional_macro_routes.valhalla_timeout_sec"]), int(c["probe_regional_macro_routes.valhalla_matrix_src_chunk"]), int(c["probe_regional_macro_routes.valhalla_matrix_tgt_chunk"]), int(c["probe_regional_macro_routes.valhalla_max_eff_src_step"])
        if max_eff_src < 1: raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] valhalla_max_eff_src_step must be >= 1, got {max_eff_src}.")
        perim_spec = load_perimeter_spec(c, str(c["global.active_toi"]), require_enabled=False) if "global.active_toi" in c else None
        hub_lat = float(perim_spec["central_hub_lat"]) if (perim_spec is not None and "central_hub_lat" in perim_spec) else float(c["probe_regional_macro_routes.central_hub_lat"])
        hub_lon = float(perim_spec["central_hub_lon"]) if (perim_spec is not None and "central_hub_lon" in perim_spec) else float(c["probe_regional_macro_routes.central_hub_lon"])
        auto_speed_mps = float(c["probe_regional_macro_routes.offset_auto_speed_mps"])
        transit_dt = str(resolve_active_gtfs_profile(c)["transit_reference_datetime"])
        io_workers = max(1, min(int(c["probe_regional_macro_routes.valhalla_io_workers"]), int(c["global.io_max_workers"])))
        rg_size, flush_min_rows = int(c["global.parquet_row_group_size"]), int(c["probe_regional_macro_routes.chunk_flush_min_rows"])
        neg_codes, coalesce_res, max_stored_tt, inflight_mult, fallback_min_auto_m = (
            [int(x) for x in c["global.valhalla_negative_cache_error_codes"]],
            int(c["global.valhalla_coalesce_parent_h3_res"]), int(c["global.valhalla_max_stored_tt_sec"]),
            int(c["global.valhalla_max_inflight_multiplier"]), int(c["probe_regional_macro_routes.probe_fallback_min_auto_dist_m"]),
        )
        cache_info, macro_cp, probe_cp, m_hits, m_delta = None, None, None, 0, 0
        pin_scope: List[str] = []
        tc_routes: List[Tuple[int, int, int, float, int]] = []
        if use_cache:
            cache_info = resolve_valhalla_cache_paths(c)
            pin_scope = parse_pinned_res6_scope(c["global.pinned_res6_scope"]) if "global.pinned_res6_scope" in c else []
            macro_cp, probe_cp = cache_info["macro_edges_res9_dir"], cache_info["transit_probes_res9_dir"]
            m_hits, m_delta, m_items = split_edge_cache_delta(self.conn, macro_cp, "parent_res9", "tmp_macro_srcs_flat", "tmp_macro_tgts_flat", False, pinned_scope=pin_scope or None)
            tasks_spec = coalesce_valhalla_r7_tasks(m_items, src_step, tgt_step, coalesce_res, max_eff_src) if m_delta > 0 else []
            del m_items
            _, probe_origins, hub_by_r9, fanout_by_rep = self._build_macro_tasks_and_probe_plan([], parent_origins, src_step, tgt_step)
            cached_probes, missing_probes = split_probe_cache_delta(self.conn, probe_cp, probe_origins, hub_by_r9, hub_lat, hub_lon, pinned_scope=pin_scope or None)
            for res in cached_probes:
                for child_r9 in fanout_by_rep.get(res[0], [res[0]]):
                    tc_routes.append((child_r9, res[1], res[2], res[3], res[4]))
            logger.info(
                f"[REG-VAL-11] Valhalla macro cache (fp={cache_info['fingerprint']}): edge_hits={m_hits:,}, edge_delta={m_delta:,}, "
                f"probe_hits={len(cached_probes):,}, probe_delta={len(missing_probes):,}, http_reqs={len(tasks_spec) + len(missing_probes):,}"
            )
        else:
            tasks_spec, probe_origins, hub_by_r9, fanout_by_rep = self._build_macro_tasks_and_probe_plan(batches, parent_origins, src_step, tgt_step)
            missing_probes = [(o[0], o[1], o[2], *hub_by_r9.get(o[0], (0, hub_lat, hub_lon))) for o in probe_origins]
        batches.clear()

        chunks_dir: Optional[Path] = None
        new_probe_rows: List[Tuple[int, int, int, int, float, int]] = []
        if tasks_spec or not use_cache:
            _, chunks_dir = self.create_temp_workspace("macro_res9_edges")
            write_valhalla_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size, origin_col="parent_res9")
        total_reqs = len(tasks_spec) + len(missing_probes)
        if total_reqs > 0:
            tracker = ProgressTracker(total=total_reqs, in_flight=min(io_workers, total_reqs), unit="req")
            chunk_idx, row_buf = 1, []
            with heartbeat_monitor("36.2 Parallel Macro Matrix & Multimodal /route Probes", "probe_regional_macro_routes", tracker=tracker):
                max_inflight, mat_iter, prb_iter = io_workers * inflight_mult, iter(enumerate(tasks_spec)), iter(enumerate(missing_probes))
                all_futs: Dict[Any, Tuple[str, int]] = {}
                pool, aborted = ThreadPoolExecutor(max_workers=io_workers), False
                try:
                    while True:
                        while len(all_futs) < max_inflight:
                            nxt_m = next(mat_iter, None)
                            if nxt_m is not None:
                                idx, (m, s_list, t_list) = nxt_m
                                all_futs[pool.submit(self._call_valhalla_macro_batch, api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx, use_cache, neg_codes, max_eff_src)] = ("mat", 0)
                                continue
                            nxt_p = next(prb_iter, None)
                            if nxt_p is not None:
                                idx, (r9, lon, lat, h_r11, h_lat, h_lon) = nxt_p
                                all_futs[pool.submit(self._probe_single_parent_route, api_urls, transit_dt, (r9, lon, lat), h_lat, h_lon, timeout_s, auto_speed_mps, fallback_min_auto_m, use_cache, idx)] = ("probe", h_r11)
                                continue
                            break
                        if not all_futs: break
                        done, _ = wait(all_futs, return_when=FIRST_COMPLETED)
                        for f in done:
                            (kind, h_r11), res = all_futs.pop(f), f.result()
                            tracker.step(1)
                            if kind == "mat" and res and chunks_dir is not None:
                                row_buf.extend(res)
                                if len(row_buf) >= flush_min_rows:
                                    write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col="parent_res9")
                                    chunk_idx += 1; row_buf.clear()
                            elif kind == "probe" and res is not None:
                                if use_cache:
                                    new_probe_rows.append((res[0], h_r11, res[1], res[2], res[3], res[4]))
                                if res[2] > 0:
                                    for child_r9 in fanout_by_rep.get(res[0], [res[0]]):
                                        tc_routes.append((child_r9, res[1], res[2], res[3], res[4]))
                    if row_buf and chunks_dir is not None:
                        write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col="parent_res9")
                        row_buf.clear()
                except Exception as e:
                    aborted = True
                    for pf in all_futs: pf.cancel()
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise RuntimeError(f"[GLOBAL-ARC-27] Critical Error in Macro Valhalla Worker: {e}") from e
                finally:
                    try:
                        if not aborted: pool.shutdown(wait=True)
                    finally:
                        get_thread_valhalla_session(close_all=True)
        tasks_spec.clear(); missing_probes.clear()
        t0 = log_perf("36.2 Parallel Macro Matrix & Multimodal /route Probes", t0, "probe_regional_macro_routes", conn=self.conn)

        with heartbeat_monitor("36.3 Finalize Macro Edges & Transit Hub Probes", "probe_regional_macro_routes"):
            if use_cache and cache_info is not None and macro_cp is not None and probe_cp is not None:
                m_stats = finalize_valhalla_edge_cache_view(self, True, macro_cp, cache_info, chunks_dir, "parent_res9", rg_size, ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), "v_macro_valhalla_delta", "v_macro_valhalla_raw", m_hits, m_delta, "macro_edges_res9_cache", max_stored_tt)
                if new_probe_rows:
                    p_rows = upsert_probe_cache_atomic(self.conn, probe_cp, new_probe_rows, rg_size, ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), max_stored_tt, pinned_scope=pin_scope or None)
                    m_stats["transit_probes_res9_cache"] = {"rows": p_rows, "delta": len(new_probe_rows)}
                if m_stats: write_valhalla_cache_manifest(cache_info, m_stats)
            elif chunks_dir is not None: self.create_chunks_view("v_macro_valhalla_raw", chunks_dir)
            t0d_rel = targets_0d_expr if (targets_0d_expr and self.get_relation_columns(targets_0d_expr)) else "tmp_empty_36_t0d"
            self.conn.register("v_macro_tc_probes", pa.Table.from_pydict({
                "parent_res9": pa.array([r[0] for r in tc_routes], type=pa.int64()), "tt_transit_hub_s": pa.array([r[1] for r in tc_routes], type=pa.int32()),
                "tt_auto_hub_s": pa.array([r[2] for r in tc_routes], type=pa.int32()), "tc_vs_car_ratio": pa.array([r[3] for r in tc_routes], type=pa.float64()),
                "d_auto_m": pa.array([r[4] for r in tc_routes], type=pa.int32()),
            }))
            try:
                s2 = (_MACRO_SQL_DIR / "02_finalize_macro_edges.sql").read_text(encoding="utf-8")
                self.conn.execute(self.render_sql(
                    s2, out_macro_edges_table=out_macro_edges_table, out_probes_table=out_probes_table, targets_0d_expr=t0d_rel, max_stored_tt_sec=max_stored_tt,
                    stop_access_grid_m=float(c["probe_regional_macro_routes.stop_access_grid_m"]), offset_walk_mps=float(c["probe_regional_macro_routes.offset_walk_speed_mps"]),
                    transit_fallback_walk_sec=float(c["probe_regional_macro_routes.transit_fallback_walk_sec"]), transit_wait_penalty_sec=float(c["probe_regional_macro_routes.transit_wait_penalty_sec"]),
                    offset_auto_mps=auto_speed_mps, transit_tram_rail_speed_mps=float(c["probe_regional_macro_routes.transit_tram_rail_speed_mps"]),
                    transit_bus_speed_mps=float(c["probe_regional_macro_routes.transit_bus_speed_mps"]), probe_fallback_tt_sec=int(c["probe_regional_macro_routes.probe_fallback_tt_sec"]),
                ))
            finally:
                self.conn.unregister("v_macro_tc_probes")
        log_perf("36.3 Finalize Macro Edges & Transit Hub Probes", t0, "probe_regional_macro_routes", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["probe_regional_macro_routes.export_ascii_reports"]):
            return [self.generate_macro_routes_audit_report(reports_out_dir, out_macro_edges_table, out_probes_table)[1]]
        return []
