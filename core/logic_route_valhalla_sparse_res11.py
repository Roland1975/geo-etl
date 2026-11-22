# core/logic_route_valhalla_sparse_res11.py
# VERSION ID: 11

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.route_valhalla_sparse_res11 import ValhallaSparseAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker,
    bind_cached_edges_view,
    call_valhalla_matrix_batch,
    coalesce_valhalla_r7_tasks,
    get_thread_valhalla_session,
    heartbeat_monitor,
    log_perf,
    resolve_valhalla_cache_paths,
    split_edge_cache_delta,
    upsert_edge_cache_atomic,
    write_valhalla_cache_manifest,
    write_valhalla_chunk_parquet,
)

logger = logging.getLogger(__name__)
_SPARSE_SQL_DIR = Path("core/sql/route_valhalla_sparse_res11")

__all__ = ["RouteValhallaSparseRes11Processor"]


class RouteValhallaSparseRes11Processor(ValhallaSparseAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-07], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-39], [GLOBAL-ARC-43], [GLOBAL-ARC-44],
    [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Sparse H3 Res 11 Dual-Valhalla Matrix Router with Incremental Parquet Cache & d=0 Short-Circuit.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._last_valhalla_http_sec: float = 0.0
        self._last_valhalla_reqs_cnt: int = 0

    def _create_all_empty_outputs(self, out_sparse_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_sparse_table}")
        self.create_empty_contract_relation(
            out_sparse_table, ParquetContractValidator.get_sparse_edges_res11_contract(), is_view=False
        )

    @staticmethod
    def _write_sparse_chunk_parquet(
        chunk_path: Path,
        rows: List[Tuple[int, int, str, int, int]],
        row_group_size: int,
    ) -> int:
        """1. Streams a single batch of Valhalla H3 Res 11 edges to a ZSTD-compressed Parquet chunk [GLOBAL-ARC-43]."""
        return write_valhalla_chunk_parquet(chunk_path, rows, row_group_size, origin_col="origin_res11")

    @staticmethod
    def _call_valhalla_sparse_batch(
        api_urls: Union[str, Sequence[str]],
        mode: str,
        sources: List[Tuple[int, float, float]],
        targets: List[Tuple[int, float, float]],
        timeout_sec: int,
        src_step: int,
        tgt_step: int,
        batch_idx: int = 0,
        include_unreachable: bool = False,
    ) -> List[Tuple[int, int, str, int, int]]:
        """1. Queries /sources_to_targets in Round-Robin across api_urls without self-loop d=0 pairs."""
        return call_valhalla_matrix_batch(
            api_urls, mode, sources, targets, timeout_sec, src_step, tgt_step,
            batch_idx=batch_idx, skip_self_loop=True, include_unreachable=include_unreachable,
        )

    def _prepare_sparse_blocks(
        self,
        origins_res11_expr: Optional[str],
        targets_0d_expr: Optional[str],
        targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str],
        targets_2d_sn_expr: Optional[str],
        skip_py_fetch: bool = False,
    ) -> List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]]:
        """1. Unifies targets 31..34, computes d=0 short-circuits, and builds LPT-sorted modal block batches."""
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
        self.conn.execute(
            self.render_sql(
                s1, origins_res11_expr=origins_res11_expr, targets_0d_expr=t0d_s, targets_1d_expr=t1d_s,
                targets_2d_s1_expr=t2d_s1, targets_2d_sn_expr=t2d_sn, valhalla_fetch_margin_cap=margin_cap,
                max_walk_d2=max_walk_m * max_walk_m, max_bike_d2=max_bike_m * max_bike_m, max_auto_d2=max_auto_m * max_auto_m,
            )
        )
        n_anchors = self.conn.execute("SELECT COUNT(*) FROM tmp_unique_target_anchors_res11").fetchone()
        if not n_anchors or int(n_anchors[0]) == 0:
            return []
        if skip_py_fetch:
            n_src = self.conn.execute("SELECT COUNT(*) FROM tmp_sparse_block_srcs_flat").fetchone()
            n_tgt = self.conn.execute("SELECT COUNT(*) FROM tmp_sparse_block_tgts_flat").fetchone()
            return [(1, [], {})] if (n_src and int(n_src[0]) > 0 and n_tgt and int(n_tgt[0]) > 0) else []

        srcs_by_blk: Dict[int, List[Tuple[int, float, float]]] = {}
        for r in self.conn.execute("SELECT block_res8, origin_res11, lon, lat FROM tmp_sparse_block_srcs_flat").fetchall():
            srcs_by_blk.setdefault(int(r[0]), []).append((int(r[1]), float(r[2]), float(r[3])))

        tgts_by_blk: Dict[int, Dict[str, List[Tuple[int, float, float]]]] = {}
        for r in self.conn.execute(
            "SELECT block_res8, target_res11, lon, lat, elig_walk, elig_bike, elig_auto FROM tmp_sparse_block_tgts_flat"
        ).fetchall():
            blk, pt = int(r[0]), (int(r[1]), float(r[2]), float(r[3]))
            m_dict = tgts_by_blk.setdefault(blk, {"pedestrian": [], "bicycle": [], "auto": []})
            for idx_m, m_key in ((4, "pedestrian"), (5, "bicycle"), (6, "auto")):
                if bool(r[idx_m]):
                    m_dict[m_key].append(pt)

        batches = [(blk, s_list, tgts_by_blk[blk]) for blk, s_list in srcs_by_blk.items() if s_list and tgts_by_blk.get(blk)]
        batches.sort(key=lambda item: (-len(item[1]) * sum(len(v) for v in item[2].values()), item[0]))
        return batches

    def process_sparse_valhalla_res11(
        self,
        origins_res11_expr: Optional[str],
        targets_0d_expr: Optional[str],
        targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str],
        targets_2d_sn_expr: Optional[str],
        out_sparse_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes sparse H3 Res 11 Valhalla matrix routing (with incremental Parquet cache), d=0 short-circuits, and audit."""
        use_cache = bool(self.config["route_valhalla_sparse_res11.use_valhalla_cache"])
        use_prefilter = bool(self.config["route_valhalla_sparse_res11.use_isochrones_prefilter"])
        t0 = time.time()
        with heartbeat_monitor("35.1 Unify Targets 31..34 & Compute d=0 Short-Circuits", "route_valhalla_sparse_res11"):
            batches = self._prepare_sparse_blocks(
                origins_res11_expr, targets_0d_expr, targets_1d_expr, targets_2d_s1_expr, targets_2d_sn_expr,
                skip_py_fetch=(use_cache or use_prefilter),
            )
        t0 = log_perf("35.1 Unify Targets 31..34 & Compute d=0 Short-Circuits", t0, "route_valhalla_sparse_res11", conn=self.conn)
        if not batches:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in route_valhalla_sparse_res11.")
            self._create_all_empty_outputs(out_sparse_table)
            return []

        api_urls = [str(u) for u in self.config["route_valhalla_sparse_res11.valhalla_api_urls"]]
        timeout_s = int(self.config["route_valhalla_sparse_res11.valhalla_timeout_sec"])
        src_step = int(self.config["route_valhalla_sparse_res11.valhalla_matrix_src_chunk"])
        tgt_step = int(self.config["route_valhalla_sparse_res11.valhalla_matrix_tgt_chunk"])
        io_workers = max(
            1, min(int(self.config["route_valhalla_sparse_res11.valhalla_io_workers"]), int(self.config["global.io_max_workers"]))
        )
        rg_size = int(self.config["global.parquet_row_group_size"])
        flush_min_rows = int(self.config["route_valhalla_sparse_res11.chunk_flush_min_rows"])

        cache_info: Optional[Dict[str, Any]] = None
        cache_path: Optional[Path] = None
        n_hits, n_delta = 0, 0
        if use_cache:
            cache_info = resolve_valhalla_cache_paths(self.config)
            cache_path = cache_info["edges_res11_path"]
            n_hits, n_delta, delta_items = split_edge_cache_delta(
                self.conn, cache_path, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat",
                True, iso_prefilter_cfg=self.config,
            )
            tasks_spec = coalesce_valhalla_r7_tasks(delta_items, src_step, tgt_step) if n_delta > 0 else []
            logger.info(
                f"[REG-VAL-11] Valhalla sparse cache (fp={cache_info['fingerprint']}): "
                f"hits={n_hits:,}, delta={n_delta:,}, http_reqs={len(tasks_spec):,}"
            )
        elif use_prefilter:
            _, _, block_mode_items = split_edge_cache_delta(
                self.conn, None, "origin_res11", "tmp_sparse_block_srcs_flat", "tmp_sparse_block_tgts_flat",
                True, iso_prefilter_cfg=self.config,
            )
            tasks_spec = coalesce_valhalla_r7_tasks(block_mode_items, src_step, tgt_step)
        else:
            block_mode_items = [
                (blk, m, [(s[0], s[1], s[2], frozenset(pt[0] for pt in t_map[m])) for s in s_list], t_map[m])
                for blk, s_list, t_map in batches for m in ("pedestrian", "bicycle", "auto") if t_map.get(m)
            ]
            tasks_spec = coalesce_valhalla_r7_tasks(block_mode_items, src_step, tgt_step)

        total_reqs = len(tasks_spec)
        self._last_valhalla_reqs_cnt = total_reqs
        t_http_start = time.time()
        chunks_dir: Optional[Path] = None
        if tasks_spec or not use_cache:
            _, chunks_dir = self.create_temp_workspace("sparse_res11_edges")
            self._write_sparse_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size)
            tracker = ProgressTracker(total=max(1, total_reqs), in_flight=min(io_workers, max(1, total_reqs)), unit="req")
            chunk_idx = 1
            row_buf: List[Tuple[int, int, str, int, int]] = []
            with heartbeat_monitor("35.2 Parallel Sparse Valhalla /sources_to_targets", "route_valhalla_sparse_res11", tracker=tracker):
                if tasks_spec:
                    max_inflight = io_workers * 4
                    task_iter = iter(enumerate(tasks_spec))
                    pending: Set[Any] = set()
                    try:
                        with ThreadPoolExecutor(max_workers=io_workers) as pool:
                            try:
                                while True:
                                    while len(pending) < max_inflight:
                                        nxt = next(task_iter, None)
                                        if nxt is None:
                                            break
                                        idx, (m, s_list, t_list) = nxt
                                        pending.add(
                                            pool.submit(
                                                self._call_valhalla_sparse_batch,
                                                api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx, use_cache,
                                            )
                                        )
                                    if not pending:
                                        break
                                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                                    for f in done:
                                        rows = f.result()
                                        tracker.step(1)
                                        if rows:
                                            row_buf.extend(rows)
                                            if len(row_buf) >= flush_min_rows:
                                                self._write_sparse_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size)
                                                chunk_idx += 1
                                                row_buf.clear()
                                if row_buf:
                                    self._write_sparse_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size)
                                    row_buf.clear()
                            except Exception as e:
                                for pf in pending:
                                    pf.cancel()
                                pool.shutdown(wait=False, cancel_futures=True)
                                raise RuntimeError(f"[GLOBAL-ARC-27] Critical Error in Sparse Valhalla Worker: {e}") from e
                    finally:
                        get_thread_valhalla_session(close_all=True)
        self._last_valhalla_http_sec = round(max(0.0, time.time() - t_http_start), 2)
        t0 = log_perf("35.2 Parallel Sparse Valhalla /sources_to_targets", t0, "route_valhalla_sparse_res11", conn=self.conn)

        with heartbeat_monitor("35.3 Finalize Sparse H3 Res 11 Edges & Modal Pruning", "route_valhalla_sparse_res11"):
            if use_cache and cache_path is not None and cache_info is not None:
                if chunks_dir is not None:
                    had_prev = cache_path.is_file()
                    self.create_chunks_view("v_sparse_valhalla_delta", chunks_dir)
                    c_rows = upsert_edge_cache_atomic(
                        self.conn, cache_path, "v_sparse_valhalla_delta", "origin_res11", rg_size,
                        ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
                    )
                    write_valhalla_cache_manifest(cache_info, {"edges_res11_cache": {"rows": c_rows, "hits": n_hits, "delta": n_delta}})
                    if had_prev:
                        bind_cached_edges_view(self.conn, "v_sparse_valhalla_raw", cache_path, "origin_res11")
                    else:
                        self.create_chunks_view("v_sparse_valhalla_raw", chunks_dir)
                elif cache_path.is_file() and n_hits > 0:
                    bind_cached_edges_view(self.conn, "v_sparse_valhalla_raw", cache_path, "origin_res11")
                else:
                    self.create_empty_contract_relation(
                        "v_sparse_valhalla_raw", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), is_view=True
                    )
            elif chunks_dir is not None:
                self.create_chunks_view("v_sparse_valhalla_raw", chunks_dir)
            s2 = (_SPARSE_SQL_DIR / "02_finalize_sparse_edges.sql").read_text(encoding="utf-8")
            self.conn.execute(self.render_sql(s2, out_sparse_table=out_sparse_table))
        log_perf("35.3 Finalize Sparse H3 Res 11 Edges & Modal Pruning", t0, "route_valhalla_sparse_res11", conn=self.conn)

        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_sparse_table}").fetchone()
        if not res_cnt or int(res_cnt[0]) == 0:
            self._create_all_empty_outputs(out_sparse_table)
            return []
        if reports_out_dir is not None and bool(self.config["route_valhalla_sparse_res11.export_ascii_reports"]):
            _, rep_txt = self.generate_valhalla_sparse_audit_report(reports_out_dir, out_sparse_table)
            return [rep_txt]
        return []
