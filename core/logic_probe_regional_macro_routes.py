# core/logic_probe_regional_macro_routes.py
# VERSION ID: 09

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import duckdb
import pyarrow as pa
import requests

from core.base_processor import BaseProcessor
from core.mixins.probe_regional_macro_routes import MacroRoutesAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker, bind_cached_edges_view, call_valhalla_matrix_batch, coalesce_valhalla_r7_tasks,
    get_thread_valhalla_session, heartbeat_monitor, log_perf, resolve_valhalla_cache_paths,
    split_edge_cache_delta, split_probe_cache_delta, upsert_edge_cache_atomic, upsert_probe_cache_atomic,
    write_valhalla_cache_manifest, write_valhalla_chunk_parquet,
)

logger = logging.getLogger(__name__)
_MACRO_SQL_DIR = Path("core/sql/probe_regional_macro_routes")

__all__ = ["ProbeRegionalMacroRoutesProcessor"]


class ProbeRegionalMacroRoutesProcessor(MacroRoutesAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-06], [REG-VAL-07], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-14],
    [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-39], [GLOBAL-ARC-43],
    [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Regional Macro K-NN Router (parent_res9 -> K macro targets) & Incremental Multimodal /route Prober.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_macro_edges_table: str, out_probes_table: str) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_macro_edges_table}")
        self.conn.execute(f"DROP TABLE IF EXISTS {out_probes_table}")
        self.create_empty_contract_relation(out_macro_edges_table, ParquetContractValidator.get_macro_edges_res9_contract(), is_view=False)
        self.create_empty_contract_relation(out_probes_table, ParquetContractValidator.get_transit_hub_probes_res9_contract(), is_view=False)

    @staticmethod
    def _write_macro_chunk_parquet(chunk_path: Path, rows: List[Tuple[int, int, str, int, int]], row_group_size: int) -> int:
        """1. Streams a single batch of macro Res 9 edges to a ZSTD-compressed Parquet chunk [GLOBAL-ARC-43]."""
        return write_valhalla_chunk_parquet(chunk_path, rows, row_group_size, origin_col="parent_res9")

    @staticmethod
    def _call_valhalla_macro_batch(
        api_urls: Union[str, Sequence[str]], mode: str, sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]], timeout_sec: int, src_step: int, tgt_step: int,
        batch_idx: int = 0, include_unreachable: bool = False,
    ) -> List[Tuple[int, int, str, int, int]]:
        """1. Queries /sources_to_targets in Round-Robin across api_urls for regional macro targets."""
        return call_valhalla_matrix_batch(
            api_urls, mode, sources, targets, timeout_sec, src_step, tgt_step,
            batch_idx=batch_idx, skip_self_loop=False, include_unreachable=include_unreachable,
        )

    @staticmethod
    def _probe_single_parent_route(
        api_url: str, transit_dt: str, origin: Tuple[int, float, float],
        hub_lat: float, hub_lon: float, timeout_sec: int, include_unreachable: bool = False,
    ) -> Optional[Tuple[int, int, int, float, int]]:
        """1. Probes /route in auto and multimodal for a single parent Res 9 anchor (retains auto when multimodal is 400)."""
        p_res9, lon, lat = origin
        session = get_thread_valhalla_session(4)
        try:
            locs = [{"lat": lat, "lon": lon}, {"lat": hub_lat, "lon": hub_lon}]
            r_auto = session.post(f"{api_url}/route", json={"locations": locs, "costing": "auto"}, timeout=timeout_sec)
            r_tc = session.post(
                f"{api_url}/route",
                json={"locations": locs, "costing": "multimodal", "date_time": {"type": 1, "value": transit_dt}},
                timeout=timeout_sec,
            )
            try:
                if r_auto.status_code == 200:
                    s_auto = r_auto.json().get("trip", {}).get("summary", {})
                    t_auto = int(round(float(s_auto.get("time", 0) or 0)))
                    d_auto_m = int(round(float(s_auto.get("length", 0.0) or 0.0) * 1000.0)) or max(1000, int(round(t_auto * 9.7)))
                    t_tc = int(round(float(r_tc.json().get("trip", {}).get("summary", {}).get("time", 0) or 0))) if r_tc.status_code == 200 else 0
                    if t_auto > 0:
                        return (p_res9, t_tc, t_auto, round(t_tc / float(t_auto), 2) if t_tc > 0 else 0.0, d_auto_m)
                elif include_unreachable and r_auto.status_code == 400:
                    return (p_res9, -1, -1, 0.0, -1)
            finally:
                r_auto.close()
                r_tc.close()
        except requests.RequestException:
            return None
        return None

    def _prepare_macro_blocks(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], skip_py_fetch: bool = False,
    ) -> Tuple[List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]], List[Tuple[int, float, float]]]:
        """1. Prepares parent_res9 anchors and K-NN macro targets per h3_res8 block."""
        self.get_routing_tuples_36_cfg()
        if not origins_res11_expr or not self.get_relation_columns(origins_res11_expr):
            return [], []
        t0d_s = self.ensure_relation_or_empty(targets_0d_expr, "tmp_empty_36_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract())
        t1d_s = self.ensure_relation_or_empty(targets_1d_expr, "tmp_empty_36_t1d", ParquetContractValidator.get_targets_1d_line_res11_contract())
        t2d_s1 = self.ensure_relation_or_empty(targets_2d_s1_expr, "tmp_empty_36_t2d_s1", ParquetContractValidator.get_targets_2d_single_street_contract())
        t2d_sn = self.ensure_relation_or_empty(targets_2d_sn_expr, "tmp_empty_36_t2d_sn", ParquetContractValidator.get_targets_2d_multi_street_contract())

        max_walk_m = float(self.config["probe_regional_macro_routes.max_walk_euclid_m"])
        max_bike_m = float(self.config["probe_regional_macro_routes.max_bike_euclid_m"])
        s1 = (_MACRO_SQL_DIR / "01_macro_parents_and_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s1, origins_res11_expr=origins_res11_expr, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s,
            targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn,
            max_walk_d2=max_walk_m * max_walk_m, max_bike_d2=max_bike_m * max_bike_m,
        ))
        parent_origins = [
            (int(r[0]), float(r[1]), float(r[2]))
            for r in self.conn.execute("SELECT parent_res9, lon, lat FROM tmp_macro_sampled_parents ORDER BY parent_res9").fetchall()
        ]
        if not parent_origins or skip_py_fetch:
            return [], parent_origins

        srcs_by_blk: Dict[int, List[Tuple[int, float, float]]] = {}
        for r in self.conn.execute("SELECT block_res8, parent_res9, lon, lat FROM tmp_macro_srcs_flat").fetchall():
            srcs_by_blk.setdefault(int(r[0]), []).append((int(r[1]), float(r[2]), float(r[3])))
        tgts_by_blk: Dict[int, Dict[str, List[Tuple[int, float, float]]]] = {}
        for r in self.conn.execute("SELECT block_res8, target_res11, lon, lat, elig_walk, elig_bike, elig_auto FROM tmp_macro_tgts_flat").fetchall():
            blk, pt = int(r[0]), (int(r[1]), float(r[2]), float(r[3]))
            m_dict = tgts_by_blk.setdefault(blk, {"pedestrian": [], "bicycle": [], "auto": []})
            for idx_m, m_key in ((4, "pedestrian"), (5, "bicycle"), (6, "auto")):
                if bool(r[idx_m]):
                    m_dict[m_key].append(pt)
        batches = [(blk, s_list, tgts_by_blk[blk]) for blk, s_list in srcs_by_blk.items() if s_list and tgts_by_blk.get(blk)]
        batches.sort(key=lambda item: (-len(item[1]) * sum(len(v) for v in item[2].values()), item[0]))
        return batches, parent_origins

    def process_regional_macro_routes(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], out_macro_edges_table: str,
        out_probes_table: str, reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes K-NN macro Valhalla matrix routing, incremental multimodal /route probes, and ASCII audit."""
        use_cache = bool(self.config["probe_regional_macro_routes.use_valhalla_cache"])
        t0 = time.time()
        with heartbeat_monitor("36.1 Prepare H3 Res 9 Parent Anchors & K-NN Macro Targets", "probe_regional_macro_routes"):
            batches, parent_origins = self._prepare_macro_blocks(
                origins_res11_expr, targets_0d_expr, targets_1d_expr, targets_2d_s1_expr, targets_2d_sn_expr, skip_py_fetch=use_cache
            )
        t0 = log_perf("36.1 Prepare H3 Res 9 Parent Anchors & K-NN Macro Targets", t0, "probe_regional_macro_routes", conn=self.conn)
        if not parent_origins:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in probe_regional_macro_routes.")
            self._create_all_empty_outputs(out_macro_edges_table, out_probes_table)
            return []

        api_urls = [str(u) for u in self.config["probe_regional_macro_routes.valhalla_api_urls"]]
        timeout_s = int(self.config["probe_regional_macro_routes.valhalla_timeout_sec"])
        src_step = int(self.config["probe_regional_macro_routes.valhalla_matrix_src_chunk"])
        tgt_step = int(self.config["probe_regional_macro_routes.valhalla_matrix_tgt_chunk"])
        hub_lat = float(self.config["probe_regional_macro_routes.central_hub_lat"])
        hub_lon = float(self.config["probe_regional_macro_routes.central_hub_lon"])
        ref_d = str(self.config["global.transit_reference_date"]).strip().strip('"').strip("'")
        ref_t = str(self.config["global.transit_reference_time"]).strip().strip('"').strip("'")
        io_workers = max(1, min(int(self.config["probe_regional_macro_routes.valhalla_io_workers"]), int(self.config["global.io_max_workers"])))
        rg_size = int(self.config["global.parquet_row_group_size"])
        flush_min_rows = int(self.config["probe_regional_macro_routes.chunk_flush_min_rows"])

        cache_info: Optional[Dict[str, Any]] = None
        macro_cp: Optional[Path] = None
        probe_cp: Optional[Path] = None
        m_hits, m_delta = 0, 0
        tc_routes: List[Tuple[int, int, int, float, int]] = []
        if use_cache:
            cache_info = resolve_valhalla_cache_paths(self.config)
            macro_cp, probe_cp = cache_info["macro_edges_res9_path"], cache_info["transit_probes_res9_path"]
            m_hits, m_delta, m_items = split_edge_cache_delta(
                self.conn, macro_cp, "parent_res9", "tmp_macro_srcs_flat", "tmp_macro_tgts_flat", False
            )
            tasks_spec = coalesce_valhalla_r7_tasks(m_items, src_step, tgt_step) if m_delta > 0 else []
            _, probe_origins, hub_by_r9, fanout_by_rep = self._build_macro_tasks_and_probe_plan([], parent_origins, src_step, tgt_step)
            cached_probes, missing_probes = split_probe_cache_delta(self.conn, probe_cp, probe_origins, hub_by_r9, hub_lat, hub_lon)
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

        chunks_dir: Optional[Path] = None
        new_probe_rows: List[Tuple[int, int, int, int, float, int]] = []
        if tasks_spec or not use_cache:
            _, chunks_dir = self.create_temp_workspace("macro_res9_edges")
            self._write_macro_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size)
        total_reqs = len(tasks_spec) + len(missing_probes)
        if total_reqs > 0:
            tracker = ProgressTracker(total=total_reqs, in_flight=min(io_workers, total_reqs), unit="req")
            chunk_idx, row_buf = 1, []
            with heartbeat_monitor("36.2 Parallel Macro Matrix & Multimodal /route Probes", "probe_regional_macro_routes", tracker=tracker):
                max_inflight, mat_iter, prb_iter = io_workers * 4, iter(enumerate(tasks_spec)), iter(enumerate(missing_probes))
                all_futs: Dict[Any, Tuple[str, int]] = {}
                try:
                    with ThreadPoolExecutor(max_workers=io_workers) as pool:
                        try:
                            while True:
                                while len(all_futs) < max_inflight:
                                    nxt_m = next(mat_iter, None)
                                    if nxt_m is not None:
                                        idx, (m, s_list, t_list) = nxt_m
                                        all_futs[pool.submit(self._call_valhalla_macro_batch, api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx, use_cache)] = ("mat", 0)
                                        continue
                                    nxt_p = next(prb_iter, None)
                                    if nxt_p is not None:
                                        idx, (r9, lon, lat, h_r11, h_lat, h_lon) = nxt_p
                                        all_futs[pool.submit(self._probe_single_parent_route, api_urls[idx % len(api_urls)], f"{ref_d}T{ref_t}", (r9, lon, lat), h_lat, h_lon, timeout_s, use_cache)] = ("probe", h_r11)
                                        continue
                                    break
                                if not all_futs:
                                    break
                                done, _ = wait(all_futs, return_when=FIRST_COMPLETED)
                                for f in done:
                                    (kind, h_r11), res = all_futs.pop(f), f.result()
                                    tracker.step(1)
                                    if kind == "mat" and res and chunks_dir is not None:
                                        row_buf.extend(res)
                                        if len(row_buf) >= flush_min_rows:
                                            self._write_macro_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size)
                                            chunk_idx += 1
                                            row_buf.clear()
                                    elif kind == "probe" and res is not None:
                                        if use_cache:
                                            new_probe_rows.append((res[0], h_r11, res[1], res[2], res[3], res[4]))
                                        if res[2] > 0:
                                            for child_r9 in fanout_by_rep.get(res[0], [res[0]]):
                                                tc_routes.append((child_r9, res[1], res[2], res[3], res[4]))
                            if row_buf and chunks_dir is not None:
                                self._write_macro_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size)
                                row_buf.clear()
                        except Exception as e:
                            for pf in all_futs:
                                pf.cancel()
                            pool.shutdown(wait=False, cancel_futures=True)
                            raise RuntimeError(f"[GLOBAL-ARC-27] Critical Error in Macro Valhalla Worker: {e}") from e
                finally:
                    get_thread_valhalla_session(close_all=True)
        t0 = log_perf("36.2 Parallel Macro Matrix & Multimodal /route Probes", t0, "probe_regional_macro_routes", conn=self.conn)

        with heartbeat_monitor("36.3 Finalize Macro Edges & Transit Hub Probes", "probe_regional_macro_routes"):
            m_stats: Dict[str, Any] = {}
            if use_cache and cache_info is not None and macro_cp is not None and probe_cp is not None:
                if chunks_dir is not None:
                    had_prev = macro_cp.is_file()
                    self.create_chunks_view("v_macro_valhalla_delta", chunks_dir)
                    m_rows = upsert_edge_cache_atomic(self.conn, macro_cp, "v_macro_valhalla_delta", "parent_res9", rg_size, ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract())
                    m_stats["macro_edges_res9_cache"] = {"rows": m_rows, "hits": m_hits, "delta": m_delta}
                    if had_prev:
                        bind_cached_edges_view(self.conn, "v_macro_valhalla_raw", macro_cp, "parent_res9")
                    else:
                        self.create_chunks_view("v_macro_valhalla_raw", chunks_dir)
                elif macro_cp.is_file() and m_hits > 0:
                    bind_cached_edges_view(self.conn, "v_macro_valhalla_raw", macro_cp, "parent_res9")
                else:
                    self.create_empty_contract_relation("v_macro_valhalla_raw", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), is_view=True)
                if new_probe_rows:
                    p_rows = upsert_probe_cache_atomic(self.conn, probe_cp, new_probe_rows, rg_size, ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract())
                    m_stats["transit_probes_res9_cache"] = {"rows": p_rows, "delta": len(new_probe_rows)}
                if m_stats:
                    write_valhalla_cache_manifest(cache_info, m_stats)
            elif chunks_dir is not None:
                self.create_chunks_view("v_macro_valhalla_raw", chunks_dir)
            t0d_rel = targets_0d_expr if (targets_0d_expr and self.get_relation_columns(targets_0d_expr)) else "tmp_empty_36_t0d"
            self.conn.register("v_macro_tc_probes", pa.Table.from_pydict({
                "parent_res9": pa.array([r[0] for r in tc_routes], type=pa.int64()),
                "tt_transit_hub_s": pa.array([r[1] for r in tc_routes], type=pa.int32()),
                "tt_auto_hub_s": pa.array([r[2] for r in tc_routes], type=pa.int32()),
                "tc_vs_car_ratio": pa.array([r[3] for r in tc_routes], type=pa.float64()),
                "d_auto_m": pa.array([r[4] for r in tc_routes], type=pa.int32()),
            }))
            s2 = (_MACRO_SQL_DIR / "02_finalize_macro_edges.sql").read_text(encoding="utf-8")
            self.conn.execute(self.render_sql(s2, out_macro_edges_table=out_macro_edges_table, out_probes_table=out_probes_table, targets_0d_expr=t0d_rel))
        log_perf("36.3 Finalize Macro Edges & Transit Hub Probes", t0, "probe_regional_macro_routes", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["probe_regional_macro_routes.export_ascii_reports"]):
            _, rep_txt = self.generate_macro_routes_audit_report(reports_out_dir, out_macro_edges_table, out_probes_table)
            return [rep_txt]
        return []
