# core/logic_route_valhalla_sparse_res11.py

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import logging
from pathlib import Path
import shutil
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.route_valhalla_sparse_res11 import ValhallaSparseAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker, call_valhalla_matrix_batch, coalesce_valhalla_r7_tasks, fetch_valhalla_block_batches,
    finalize_valhalla_edge_cache_view, get_thread_valhalla_session, heartbeat_monitor,
    load_valhalla_routing_profiles_csv, log_perf, resolve_valhalla_cache_paths, split_edge_cache_delta,
    write_valhalla_cache_manifest, write_valhalla_chunk_parquet,
)

logger = logging.getLogger(__name__)
_SPARSE_SQL_DIR = Path("core/sql/route_valhalla_sparse_res11")
_WAVE_MARKER = "-- [WAVE_BLOCK_START]"

__all__ = ["RouteValhallaSparseRes11Processor"]


class RouteValhallaSparseRes11Processor(ValhallaSparseAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-07], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-39], [GLOBAL-ARC-43], [GLOBAL-ARC-44],
    [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Sparse H3 Res 11 Dual-Valhalla Matrix Router with H3 Res 6 Wave Streaming, Incremental Cache & d=0 Short-Circuit.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._last_valhalla_http_sec: float = 0.0
        self._last_valhalla_reqs_cnt: int = 0
        self.presorted_chunks_dir: Optional[Path] = None
        self._wave_block_sql: str = ""

    def _create_all_empty_outputs(self, out_sparse_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.presorted_chunks_dir = None
        self.conn.execute(f"DROP VIEW IF EXISTS {out_sparse_table}; DROP TABLE IF EXISTS {out_sparse_table}")
        self.create_empty_contract_relation(
            out_sparse_table, ParquetContractValidator.get_sparse_edges_res11_contract(), is_view=False
        )

    @staticmethod
    def _call_valhalla_sparse_batch(
        api_urls: Union[str, Sequence[str]], mode: str, sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]], timeout_sec: int, src_step: int, tgt_step: int,
        batch_idx: int = 0, include_unreachable: bool = False,
        negative_cache_error_codes: Optional[Sequence[int]] = None, max_eff_src_step: Optional[int] = None,
    ) -> List[Tuple[int, int, str, int, int]]:
        """1. Queries /sources_to_targets in Round-Robin across api_urls without self-loop d=0 pairs."""
        return call_valhalla_matrix_batch(
            api_urls, mode, sources, targets, timeout_sec, src_step, tgt_step,
            batch_idx=batch_idx, skip_self_loop=True, include_unreachable=include_unreachable,
            negative_cache_error_codes=negative_cache_error_codes, max_eff_src_step=max_eff_src_step,
        )

    def _prepare_sparse_blocks(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], skip_py_fetch: bool = False,
        global_only: bool = False,
    ) -> List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]]:
        """1. Unifies targets 31..34, optionally splits SQL at [WAVE_BLOCK_START], and builds block batches."""
        self.get_routing_tuples_35_cfg()
        if not origins_res11_expr or not self.get_relation_columns(origins_res11_expr):
            return []
        t0d_s, t1d_s, t2d_s1, t2d_sn = [
            self.ensure_relation_or_empty(e, n, c) for e, n, c in (
                (targets_0d_expr, "tmp_empty_35_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract()),
                (targets_1d_expr, "tmp_empty_35_t1d", ParquetContractValidator.get_targets_1d_line_res11_contract()),
                (targets_2d_s1_expr, "tmp_empty_35_t2d_s1", ParquetContractValidator.get_targets_2d_single_street_contract()),
                (targets_2d_sn_expr, "tmp_empty_35_t2d_sn", ParquetContractValidator.get_targets_2d_multi_street_contract()),
            )
        ]
        max_walk_m = float(self.config["route_valhalla_sparse_res11.max_walk_euclid_m"])
        max_bike_m = float(self.config["route_valhalla_sparse_res11.max_bike_euclid_m"])
        max_auto_m = float(self.config["route_valhalla_sparse_res11.max_auto_euclid_m"])
        margin_cap = int(self.config["route_valhalla_sparse_res11.valhalla_fetch_margin_cap"])
        s1 = (_SPARSE_SQL_DIR / "01_unify_targets_and_blocks.sql").read_text(encoding="utf-8")
        rendered_s1 = self.render_sql(
            s1, origins_res11_expr=origins_res11_expr, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s,
            targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, valhalla_fetch_margin_cap=margin_cap,
            max_walk_d2=max_walk_m * max_walk_m, max_bike_d2=max_bike_m * max_bike_m, max_auto_d2=max_auto_m * max_auto_m,
        )
        if global_only:
            if _WAVE_MARKER not in rendered_s1:
                raise RuntimeError(f"[GLOBAL-ARC-43] Missing '{_WAVE_MARKER}' in 01_unify_targets_and_blocks.sql.")
            s1_global, s1_wave = rendered_s1.split(_WAVE_MARKER, 1)
            self._wave_block_sql = s1_wave
            self.conn.execute(s1_global)
            n_anchors = self.conn.execute("SELECT COUNT(*) FROM tmp_unique_target_anchors_res11").fetchone()
            if not n_anchors or int(n_anchors[0]) == 0:
                return []
            self.conn.execute("DROP TABLE IF EXISTS tmp_sparse_origins_all; ALTER TABLE tmp_sparse_origins RENAME TO tmp_sparse_origins_all")
            return [(1, [], {})]
        self.conn.execute(rendered_s1)
        n_anchors = self.conn.execute("SELECT COUNT(*) FROM tmp_unique_target_anchors_res11").fetchone()
        if not n_anchors or int(n_anchors[0]) == 0:
            return []
        if skip_py_fetch:
            n_src = self.conn.execute("SELECT COUNT(*) FROM tmp_sparse_block_srcs_flat").fetchone()
            n_tgt = self.conn.execute("SELECT COUNT(*) FROM tmp_sparse_block_tgts_flat").fetchone()
            return [(1, [], {})] if (n_src and int(n_src[0]) > 0 and n_tgt and int(n_tgt[0]) > 0) else []
        return fetch_valhalla_block_batches(self.conn, "tmp_sparse_block_srcs_flat", "origin_res11", "tmp_sparse_block_tgts_flat")

    def _dispatch_wave_http_tasks(
        self, tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]], api_urls: List[str],
        timeout_s: int, src_step: int, tgt_step: int, io_workers: int, inflight_mult: int,
        rg_size: int, flush_min_rows: int, use_cache: bool, neg_codes: List[int], wave_label: str,
        max_eff_src_step: Optional[int] = None,
    ) -> Tuple[Optional[Path], Optional[Path]]:
        """1. Dispatches wave HTTP /sources_to_targets tasks and streams ZSTD Parquet chunks to temp_spill."""
        if not tasks_spec and use_cache:
            return None, None
        total_reqs = len(tasks_spec)
        self._last_valhalla_reqs_cnt += total_reqs
        t_http_start = time.time()
        wave_root, chunks_dir = self.create_temp_workspace("sparse_res11_edges")
        write_valhalla_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size, origin_col="origin_res11")
        tracker = ProgressTracker(total=max(1, total_reqs), in_flight=min(io_workers, max(1, total_reqs)), unit="req")
        chunk_idx, row_buf = 1, []
        with heartbeat_monitor(f"35.2 Parallel Sparse Valhalla {wave_label}", "route_valhalla_sparse_res11", tracker=tracker):
            if tasks_spec:
                max_inflight, task_iter = io_workers * inflight_mult, iter(enumerate(tasks_spec))
                pending: Set[Any] = set()
                pool, aborted = ThreadPoolExecutor(max_workers=io_workers), False
                try:
                    while True:
                        while len(pending) < max_inflight:
                            nxt = next(task_iter, None)
                            if nxt is None:
                                break
                            idx, (m, s_list, t_list) = nxt
                            pending.add(pool.submit(self._call_valhalla_sparse_batch, api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx, use_cache, neg_codes, max_eff_src_step))
                        if not pending:
                            break
                        done, pending = wait(pending, return_when=FIRST_COMPLETED)
                        for f in done:
                            rows = f.result()
                            tracker.step(1)
                            if rows:
                                row_buf.extend(rows)
                                if len(row_buf) >= flush_min_rows:
                                    write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col="origin_res11")
                                    chunk_idx += 1; row_buf.clear()
                    if row_buf:
                        write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col="origin_res11")
                        row_buf.clear()
                except Exception as e:
                    aborted = True
                    for pf in pending:
                        pf.cancel()
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise RuntimeError(f"[GLOBAL-ARC-27] Critical Error in Sparse Valhalla Worker: {e}") from e
                finally:
                    try:
                        if not aborted:
                            pool.shutdown(wait=True)
                    finally:
                        get_thread_valhalla_session(close_all=True)
        self._last_valhalla_http_sec = round(self._last_valhalla_http_sec + max(0.0, time.time() - t_http_start), 2)
        return wave_root, chunks_dir

    def _cleanup_wave_temp_objects(self, wave_out_tbl: str, wave_http_root: Optional[Path]) -> None:
        """1. Drops all wave-scoped views/temp tables and removes the wave HTTP spill directory immediately."""
        self.conn.execute(
            f"DROP VIEW IF EXISTS v_sparse_valhalla_delta; DROP VIEW IF EXISTS v_sparse_valhalla_raw; "
            f"DROP VIEW IF EXISTS v_cand_pairs_origin_res11; DROP TABLE IF EXISTS tmp_touched_r6_origin_res11; "
            f"DROP TABLE IF EXISTS tmp_delta_pairs_origin_res11; DROP TABLE IF EXISTS tmp_sparse_iso_kept_origin_res11; "
            f"DROP TABLE IF EXISTS tmp_all_candidate_edges_res11; DROP TABLE IF EXISTS tmp_sparse_blk_knn_cands; "
            f"DROP TABLE IF EXISTS tmp_sparse_block_tgts_flat; DROP TABLE IF EXISTS tmp_sparse_block_srcs_flat; "
            f"DROP TABLE IF EXISTS tmp_shortcircuit_d0_edges_res11; DROP TABLE IF EXISTS tmp_35_blk_seg_knn; DROP TABLE IF EXISTS {wave_out_tbl}"
        )
        if wave_http_root is not None:
            shutil.rmtree(wave_http_root, ignore_errors=True)
            if wave_http_root in self._temp_dirs:
                self._temp_dirs.remove(wave_http_root)

    def process_sparse_valhalla_res11(
        self, origins_res11_expr: Optional[str], targets_0d_expr: Optional[str], targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str], targets_2d_sn_expr: Optional[str], out_sparse_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes sparse H3 Res 11 Valhalla routing in H3 Res 6 streaming waves with atomic cache upserts and O(1) audit."""
        self.presorted_chunks_dir = None
        self._last_valhalla_reqs_cnt, self._last_valhalla_http_sec = 0, 0.0
        wave_size = int(self.config["route_valhalla_sparse_res11.h3_res6_wave_size"])
        if wave_size < 1:
            raise ValueError(f"[GLOBAL-ARC-25] [REG-VAL-11] h3_res6_wave_size must be >= 1, got {wave_size}.")
        use_cache = bool(self.config["route_valhalla_sparse_res11.use_valhalla_cache"])
        use_prefilter = bool(self.config["route_valhalla_sparse_res11.use_isochrones_prefilter"])
        export_ascii = bool(self.config["route_valhalla_sparse_res11.export_ascii_reports"])
        t0 = time.time()
        with heartbeat_monitor("35.1 Unify Targets 31..34 & Prepare H3 Res 6 Waves", "route_valhalla_sparse_res11"):
            has_data = self._prepare_sparse_blocks(origins_res11_expr, targets_0d_expr, targets_1d_expr, targets_2d_s1_expr, targets_2d_sn_expr, skip_py_fetch=True, global_only=True)
        t0 = log_perf("35.1 Unify Targets 31..34 & Prepare H3 Res 6 Waves", t0, "route_valhalla_sparse_res11", conn=self.conn)
        if not has_data:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in route_valhalla_sparse_res11.")
            self._create_all_empty_outputs(out_sparse_table)
            return []
        r6_tiles = [int(r[0]) for r in self.conn.execute("SELECT DISTINCT h3_res6 FROM tmp_sparse_origins_all ORDER BY h3_res6 ASC").fetchall() if r[0] is not None]
        if not r6_tiles:
            self._create_all_empty_outputs(out_sparse_table)
            return []
        waves = [r6_tiles[i : i + wave_size] for i in range(0, len(r6_tiles), wave_size)]
        c = self.config
        api_urls = [str(u) for u in c["route_valhalla_sparse_res11.valhalla_api_urls"]]
        timeout_s, src_step, tgt_step, max_eff_src = int(c["route_valhalla_sparse_res11.valhalla_timeout_sec"]), int(c["route_valhalla_sparse_res11.valhalla_matrix_src_chunk"]), int(c["route_valhalla_sparse_res11.valhalla_matrix_tgt_chunk"]), int(c["route_valhalla_sparse_res11.valhalla_max_eff_src_step"])
        if max_eff_src < 1: raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] valhalla_max_eff_src_step must be >= 1, got {max_eff_src}.")
        io_workers = max(1, min(int(c["route_valhalla_sparse_res11.valhalla_io_workers"]), int(c["global.io_max_workers"])))
        rg_size, flush_min_rows = int(c["global.parquet_row_group_size"]), int(c["route_valhalla_sparse_res11.chunk_flush_min_rows"])
        neg_codes = [int(x) for x in c["global.valhalla_negative_cache_error_codes"]]
        coalesce_res, max_stored_tt, inflight_mult = int(c["global.valhalla_coalesce_parent_h3_res"]), int(c["global.valhalla_max_stored_tt_sec"]), int(c["global.valhalla_max_inflight_multiplier"])
        matrix_modes = [p["mode"] for p in load_valhalla_routing_profiles_csv(c) if p["is_matrix_routable"]]
        cache_info = resolve_valhalla_cache_paths(c) if use_cache else None
        cache_path = cache_info["edges_res11_dir"] if cache_info is not None else None
        s2_tmpl = (_SPARSE_SQL_DIR / "02_finalize_sparse_edges.sql").read_text(encoding="utf-8")
        _, out_chunks_dir = self.create_temp_workspace("sparse_res11_presorted")
        tot_hits, tot_delta, total_exported_rows = 0, 0, 0
        last_c_stats: Dict[str, Any] = {}
        wave_state: Dict[str, Any] = {}
        wave_out_tbl = "tmp_wave_sparse_edges"
        try:
            for w_idx, w_tiles in enumerate(waves):
                w_lbl, wave_http_root = f"wave {w_idx + 1}/{len(waves)} ({len(w_tiles)} r6)", None
                try:
                    self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_sparse_origins AS SELECT * FROM tmp_sparse_origins_all WHERE h3_res6 BETWEEN {w_tiles[0]} AND {w_tiles[-1]}")
                    self.conn.execute(self._wave_block_sql)
                    w_hits, w_delta = 0, 0
                    if use_cache:
                        w_hits, w_delta, d_items = split_edge_cache_delta(self.conn, cache_path, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat", True, iso_prefilter_cfg=c)
                        tasks_spec = coalesce_valhalla_r7_tasks(d_items, src_step, tgt_step, coalesce_res, max_eff_src) if w_delta > 0 else []
                        del d_items
                        tot_hits += w_hits; tot_delta += w_delta
                    elif use_prefilter:
                        _, _, bm_items = split_edge_cache_delta(self.conn, None, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat", True, iso_prefilter_cfg=c)
                        tasks_spec = coalesce_valhalla_r7_tasks(bm_items, src_step, tgt_step, coalesce_res, max_eff_src)
                        del bm_items
                    else:
                        w_batches = fetch_valhalla_block_batches(self.conn, "tmp_sparse_block_srcs_flat", "origin_res11", "tmp_sparse_block_tgts_flat")
                        bm_items = [(blk, m, [(s[0], s[1], s[2], frozenset(pt[0] for pt in t_map[m])) for s in s_list], t_map[m]) for blk, s_list, t_map in w_batches for m in matrix_modes if t_map.get(m)]
                        tasks_spec = coalesce_valhalla_r7_tasks(bm_items, src_step, tgt_step, coalesce_res, max_eff_src)
                        del w_batches, bm_items
                    wave_http_root, wave_http_dir = self._dispatch_wave_http_tasks(tasks_spec, api_urls, timeout_s, src_step, tgt_step, io_workers, inflight_mult, rg_size, flush_min_rows, use_cache, neg_codes, w_lbl, max_eff_src)
                    tasks_spec.clear()
                    if use_cache and cache_path is not None and cache_info is not None:
                        c_stats = finalize_valhalla_edge_cache_view(
                            self, True, cache_path, cache_info, wave_http_dir, "origin_res11", rg_size,
                            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
                            "v_sparse_valhalla_delta", "v_sparse_valhalla_raw", w_hits, w_delta, "edges_res11_cache", max_stored_tt,
                        )
                        if c_stats:
                            write_valhalla_cache_manifest(cache_info, c_stats)
                            last_c_stats = c_stats
                    elif wave_http_dir is not None:
                        self.create_chunks_view("v_sparse_valhalla_raw", wave_http_dir)
                    self.conn.execute(self.render_sql(s2_tmpl, out_sparse_table=wave_out_tbl, max_stored_tt_sec=max_stored_tt))
                    w_cnt_r = self.conn.execute(f"SELECT COUNT(*) FROM {wave_out_tbl}").fetchone()
                    w_rows = int(w_cnt_r[0]) if w_cnt_r else 0
                    if w_rows > 0:
                        chunk_pq = out_chunks_dir / f"chunk_wave_{w_idx:04d}.parquet"
                        self.conn.execute(f"COPY (SELECT * FROM {wave_out_tbl} ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC) TO '{chunk_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})")
                        total_exported_rows += w_rows
                    if reports_out_dir is not None and export_ascii:
                        self.accumulate_wave_sparse_audit(wave_state, wave_out_tbl)
                finally:
                    self._cleanup_wave_temp_objects(wave_out_tbl, wave_http_root)
            if use_cache and cache_info is not None:
                if last_c_stats and "edges_res11_cache" in last_c_stats:
                    last_c_stats["edges_res11_cache"]["hits"] = tot_hits; last_c_stats["edges_res11_cache"]["delta"] = tot_delta
                    write_valhalla_cache_manifest(cache_info, last_c_stats)
                logger.info(f"[REG-VAL-11] Valhalla sparse cache (fp={cache_info['fingerprint']}): hits={tot_hits:,}, delta={tot_delta:,}, http_reqs={self._last_valhalla_reqs_cnt:,}, waves={len(waves)}")
            log_perf("35.2-35.3 Wave Streaming Sparse Routing & Modal Pruning", t0, "route_valhalla_sparse_res11", conn=self.conn)
            if total_exported_rows == 0:
                self._create_all_empty_outputs(out_sparse_table)
                return []
            self.presorted_chunks_dir = out_chunks_dir
            self.conn.execute(f"DROP VIEW IF EXISTS {out_sparse_table}; DROP TABLE IF EXISTS {out_sparse_table}")
            self.create_chunks_view(out_sparse_table, out_chunks_dir)
            reports: List[Path] = []
            if reports_out_dir is not None and export_ascii:
                _, rep_txt = self.generate_valhalla_sparse_audit_report(reports_out_dir, out_sparse_table, wave_state=wave_state)
                reports.append(rep_txt)
            return reports
        finally:
            self.conn.execute("DROP TABLE IF EXISTS tmp_sparse_origins_all; DROP TABLE IF EXISTS tmp_sparse_origins; DROP TABLE IF EXISTS tmp_35_acc_blk_impact")
