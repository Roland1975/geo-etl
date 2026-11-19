# core/logic_route_valhalla_sparse_res11.py
# VERSION ID: 06

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter

from core.base_processor import BaseProcessor
from core.mixins.route_valhalla_sparse_res11 import ValhallaSparseAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_SPARSE_SQL_DIR = Path("core/sql/route_valhalla_sparse_res11")

__all__ = ["RouteValhallaSparseRes11Processor"]


class RouteValhallaSparseRes11Processor(ValhallaSparseAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-07], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-39], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Sparse H3 Res 11 Dual-Valhalla Matrix Router with d=0 Mathematical Short-Circuit.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._routing_tuples_35_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None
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
        tbl = pa.Table.from_pydict({
            "origin_res11": pa.array([r[0] for r in rows], type=pa.int64()),
            "target_res11": pa.array([r[1] for r in rows], type=pa.int64()),
            "mode": pa.array([r[2] for r in rows], type=pa.string()),
            "travel_time_sec": pa.array([r[3] for r in rows], type=pa.int32()),
            "network_dist_m": pa.array([r[4] for r in rows], type=pa.int32()),
        })
        pq.write_table(tbl, chunk_path.as_posix(), compression="zstd", row_group_size=row_group_size)
        return len(rows)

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
    ) -> List[Tuple[int, int, str, int, int]]:
        """1. Queries /sources_to_targets in Round-Robin across api_urls without self-loop d=0 pairs."""
        urls = [api_urls] if isinstance(api_urls, str) else [str(u) for u in api_urls if str(u).strip()]
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=len(urls), pool_maxsize=len(urls))
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        rows: List[Tuple[int, int, str, int, int]] = []
        sub_idx = batch_idx
        try:
            for t_start in range(0, len(targets), tgt_step):
                t_chunk = targets[t_start : t_start + tgt_step]
                eff_src_step = max(1, max(src_step, min(len(sources), (src_step * tgt_step) // max(1, len(t_chunk)))))
                for s_start in range(0, len(sources), eff_src_step):
                    s_chunk = sources[s_start : s_start + eff_src_step]
                    if len(s_chunk) == 1 and len(t_chunk) == 1 and s_chunk[0][0] == t_chunk[0][0]:
                        continue
                    payload: Dict[str, Any] = {
                        "sources": [{"lat": s[2], "lon": s[1]} for s in s_chunk],
                        "targets": [{"lat": t[2], "lon": t[1]} for t in t_chunk],
                        "costing": mode,
                    }
                    matrix = None
                    for attempt in range(len(urls)):
                        target_url = urls[(sub_idx + attempt) % len(urls)]
                        try:
                            resp = session.post(f"{target_url}/sources_to_targets", json=payload, timeout=timeout_sec)
                            if resp.status_code == 200:
                                matrix = resp.json().get("sources_to_targets", [])
                                break
                        except requests.RequestException as req_err:
                            logger.debug(f"[REG-VAL-05] Valhalla endpoint {target_url} skipped ({mode}): {req_err}")
                    sub_idx += 1
                    if not matrix:
                        continue
                    for s_idx, row_list in enumerate(matrix):
                        s_item = s_chunk[s_idx]
                        orig_id = s_item[0]
                        allowed_tgts = s_item[3] if len(s_item) > 3 else None
                        for entry in row_list:
                            t_idx, t_sec, d_km = entry.get("to_index"), entry.get("time"), entry.get("distance")
                            if t_idx is not None and t_sec is not None and int(t_sec) >= 0:
                                tgt_id = t_chunk[int(t_idx)][0]
                                if orig_id != tgt_id and (allowed_tgts is None or tgt_id in allowed_tgts):
                                    rows.append((orig_id, tgt_id, mode, int(t_sec), int(round(float(d_km or 0.0) * 1000.0))))
        finally:
            session.close()
        return rows

    def _prepare_sparse_blocks(
        self,
        origins_res11_expr: Optional[str],
        targets_0d_expr: Optional[str],
        targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str],
        targets_2d_sn_expr: Optional[str],
    ) -> List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]]:
        """1. Unifies targets 31..34, computes d=0 short-circuits, and builds LPT-sorted modal block batches."""
        self.get_routing_tuples_35_cfg()
        if not origins_res11_expr or not self.get_relation_columns(origins_res11_expr):
            return []

        def _ensure_rel(expr: Optional[str], empty_name: str, contract: Dict[str, str]) -> str:
            if expr and self.get_relation_columns(expr):
                return expr
            self.create_empty_contract_relation(empty_name, contract, is_view=True)
            return empty_name

        t0d_s = _ensure_rel(targets_0d_expr, "tmp_empty_35_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract())
        t1d_s = _ensure_rel(targets_1d_expr, "tmp_empty_35_t1d", ParquetContractValidator.get_targets_1d_line_res11_contract())
        t2d_s1 = _ensure_rel(targets_2d_s1_expr, "tmp_empty_35_t2d_s1", ParquetContractValidator.get_targets_2d_single_street_contract())
        t2d_sn = _ensure_rel(targets_2d_sn_expr, "tmp_empty_35_t2d_sn", ParquetContractValidator.get_targets_2d_multi_street_contract())

        max_walk_m = (
            float(self.config["route_valhalla_sparse_res11.max_walk_euclid_m"])
            if "route_valhalla_sparse_res11.max_walk_euclid_m" in self.config
            else 4500.0
        )
        max_bike_m = (
            float(self.config["route_valhalla_sparse_res11.max_bike_euclid_m"])
            if "route_valhalla_sparse_res11.max_bike_euclid_m" in self.config
            else 5500.0
        )
        max_auto_m = (
            float(self.config["route_valhalla_sparse_res11.max_auto_euclid_m"])
            if "route_valhalla_sparse_res11.max_auto_euclid_m" in self.config
            else 12000.0
        )
        s1 = (_SPARSE_SQL_DIR / "01_unify_targets_and_blocks.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                origins_res11_expr=origins_res11_expr,
                targets_0d_expr=t0d_s,
                targets_1d_expr=t1d_s,
                targets_2d_s1_expr=t2d_s1,
                targets_2d_sn_expr=t2d_sn,
                max_walk_d2=max_walk_m * max_walk_m,
                max_bike_d2=max_bike_m * max_bike_m,
                max_auto_d2=max_auto_m * max_auto_m,
            )
        )
        n_anchors = self.conn.execute("SELECT COUNT(*) FROM tmp_unique_target_anchors_res11").fetchone()
        if not n_anchors or int(n_anchors[0]) == 0:
            return []

        srcs_by_blk: Dict[int, List[Tuple[int, float, float]]] = {}
        for r in self.conn.execute("SELECT block_res8, origin_res11, lon, lat FROM tmp_sparse_block_srcs_flat").fetchall():
            srcs_by_blk.setdefault(int(r[0]), []).append((int(r[1]), float(r[2]), float(r[3])))

        tgts_by_blk: Dict[int, Dict[str, List[Tuple[int, float, float]]]] = {}
        for r in self.conn.execute(
            "SELECT block_res8, target_res11, lon, lat, elig_walk, elig_bike, elig_auto FROM tmp_sparse_block_tgts_flat"
        ).fetchall():
            blk, pt = int(r[0]), (int(r[1]), float(r[2]), float(r[3]))
            m_dict = tgts_by_blk.setdefault(blk, {"pedestrian": [], "bicycle": [], "auto": []})
            if bool(r[4]):
                m_dict["pedestrian"].append(pt)
            if bool(r[5]):
                m_dict["bicycle"].append(pt)
            if bool(r[6]):
                m_dict["auto"].append(pt)

        batches = [
            (blk, s_list, tgts_by_blk[blk])
            for blk, s_list in srcs_by_blk.items()
            if s_list and tgts_by_blk.get(blk)
        ]
        batches.sort(
            key=lambda item: (
                -len(item[1]) * sum(len(v) for v in item[2].values()),
                item[0],
            )
        )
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
        """1. Executes sparse H3 Res 11 Valhalla matrix routing, d=0 short-circuits, and ASCII audit."""
        t0 = time.time()
        with heartbeat_monitor("35.1 Unify Targets 31..34 & Compute d=0 Short-Circuits", "route_valhalla_sparse_res11"):
            batches = self._prepare_sparse_blocks(
                origins_res11_expr, targets_0d_expr, targets_1d_expr, targets_2d_s1_expr, targets_2d_sn_expr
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
            1,
            min(
                int(self.config["route_valhalla_sparse_res11.valhalla_io_workers"]),
                int(self.config["global.io_max_workers"]),
            ),
        )
        rg_size = int(self.config["global.parquet_row_group_size"])

        flush_min_rows = (
            int(self.config["route_valhalla_sparse_res11.chunk_flush_min_rows"])
            if "route_valhalla_sparse_res11.chunk_flush_min_rows" in self.config
            else 250000
        )
        _, chunks_dir = self.create_temp_workspace("sparse_res11_edges")
        self._write_sparse_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size)
        by_r7_mode: Dict[Tuple[int, str], List[Tuple[List[Any], List[Tuple[int, float, float]]]]] = {}
        for blk, s_list, t_map in batches:
            r7 = _h3_int_to_parent(int(blk), 7) if int(blk) > 0 else int(blk)
            for m in ("pedestrian", "bicycle", "auto"):
                if t_map.get(m):
                    t_list = t_map[m]
                    t_ids = frozenset(pt[0] for pt in t_list)
                    s_tagged = [(s[0], s[1], s[2], t_ids) for s in s_list]
                    by_r7_mode.setdefault((r7, m), []).append((s_tagged, t_list))
        tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]] = []
        max_pairs = max(1, src_step * tgt_step)
        for (_, m), blk_items in by_r7_mode.items():
            cur_srcs: List[Any] = []
            cur_tgts_map: Dict[int, Tuple[int, float, float]] = {}
            for s_list, t_list in blk_items:
                if not cur_srcs:
                    cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
                    continue
                union_tgts = {**cur_tgts_map, **{pt[0]: pt for pt in t_list}}
                if len(union_tgts) <= tgt_step and (len(cur_srcs) + len(s_list)) * len(union_tgts) <= max_pairs:
                    cur_srcs.extend(s_list)
                    cur_tgts_map = union_tgts
                else:
                    tasks_spec.append((m, cur_srcs, list(cur_tgts_map.values())))
                    cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
            if cur_srcs:
                tasks_spec.append((m, cur_srcs, list(cur_tgts_map.values())))

        total_reqs = len(tasks_spec)
        self._last_valhalla_reqs_cnt = total_reqs
        t_http_start = time.time()
        tracker = ProgressTracker(total=max(1, total_reqs), in_flight=min(io_workers, max(1, total_reqs)), unit="req")
        chunk_idx = 1
        row_buf: List[Tuple[int, int, str, int, int]] = []
        with heartbeat_monitor("35.2 Parallel Sparse Valhalla /sources_to_targets", "route_valhalla_sparse_res11", tracker=tracker):
            if tasks_spec:
                max_inflight = io_workers * 4
                task_iter = iter(enumerate(tasks_spec))
                pending: Set[Any] = set()
                with ThreadPoolExecutor(max_workers=io_workers) as pool:
                    while True:
                        while len(pending) < max_inflight:
                            nxt = next(task_iter, None)
                            if nxt is None:
                                break
                            idx, (m, s_list, t_list) = nxt
                            pending.add(
                                pool.submit(
                                    self._call_valhalla_sparse_batch,
                                    api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx,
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
                        chunk_idx += 1
                        row_buf.clear()
        self._last_valhalla_http_sec = round(max(0.0, time.time() - t_http_start), 2)
        t0 = log_perf("35.2 Parallel Sparse Valhalla /sources_to_targets", t0, "route_valhalla_sparse_res11", conn=self.conn)

        with heartbeat_monitor("35.3 Finalize Sparse H3 Res 11 Edges & Modal Pruning", "route_valhalla_sparse_res11"):
            self.create_chunks_view("v_sparse_valhalla_raw", chunks_dir)
            s2 = (_SPARSE_SQL_DIR / "02_finalize_sparse_edges.sql").read_text(encoding="utf-8")
            self.conn.execute(self.render_sql(s2, out_sparse_table=out_sparse_table))
        log_perf("35.3 Finalize Sparse H3 Res 11 Edges & Modal Pruning", t0, "route_valhalla_sparse_res11", conn=self.conn)

        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_sparse_table}").fetchone()
        if not res_cnt or int(res_cnt[0]) == 0:
            self._create_all_empty_outputs(out_sparse_table)
            return []

        export_key = (
            "route_valhalla_sparse_res11.export_ascii_reports"
            if "route_valhalla_sparse_res11.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_valhalla_sparse_audit_report(reports_out_dir, out_sparse_table)
            return [rep_txt]
        return []
