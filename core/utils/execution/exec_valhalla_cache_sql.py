# core/utils/execution/exec_valhalla_cache_sql.py

import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_isochrone_mask import (
    apply_sparse_isochrone_prefilter,
    build_sparse_delta_items_from_view,
)

logger = logging.getLogger(__name__)


def split_edge_cache_delta(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Optional[Path],
    origin_col: str,
    srcs_tbl: str,
    tgts_tbl: str,
    skip_self_loop: bool,
    iso_prefilter_cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int, List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]]]:
    """[REG-VAL-11] & [GLOBAL-ARC-51] Resolves cache hits vs missing edge delta via DuckDB ANTI JOIN."""
    self_cond = f"AND s.{origin_col} != t.target_res11" if skip_self_loop else ""
    use_iso = iso_prefilter_cfg is not None and bool(
        iso_prefilter_cfg["route_valhalla_sparse_res11.use_isochrones_prefilter"]
    )
    core_w = "t.is_knn_core_walk::BOOLEAN" if use_iso else "FALSE::BOOLEAN"
    core_b = "t.is_knn_core_bike::BOOLEAN" if use_iso else "FALSE::BOOLEAN"
    core_a = "t.is_knn_core_auto::BOOLEAN" if use_iso else "FALSE::BOOLEAN"
    v_cand = f"v_cand_pairs_{origin_col}"
    q_cand = (
        f"CREATE OR REPLACE TEMP VIEW {v_cand} AS "
        f"SELECT s.block_res8, s.{origin_col}, s.lon AS s_lon, s.lat AS s_lat, t.target_res11, t.lon AS t_lon, t.lat AS t_lat, 'pedestrian'::VARCHAR AS mode, {core_w} AS is_knn_core "
        f"FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_walk {self_cond} "
        f"UNION ALL "
        f"SELECT s.block_res8, s.{origin_col}, s.lon AS s_lon, s.lat AS s_lat, t.target_res11, t.lon AS t_lon, t.lat AS t_lat, 'bicycle'::VARCHAR AS mode, {core_b} AS is_knn_core "
        f"FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_bike {self_cond} "
        f"UNION ALL "
        f"SELECT s.block_res8, s.{origin_col}, s.lon AS s_lon, s.lat AS s_lat, t.target_res11, t.lon AS t_lon, t.lat AS t_lat, 'auto'::VARCHAR AS mode, {core_a} AS is_knn_core "
        f"FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_auto {self_cond}"
    )
    conn.execute(q_cand)
    if use_iso and iso_prefilter_cfg is not None:
        ring_k = int(iso_prefilter_cfg["route_valhalla_sparse_res11.isochrone_prefilter_ring_k"])
        apply_sparse_isochrone_prefilter(conn, iso_prefilter_cfg, v_cand, origin_col, ring_k)
    n_total = int((conn.execute(f"SELECT COUNT(*) FROM {v_cand}").fetchone() or (0,))[0])
    if n_total == 0:
        return 0, 0, []

    if cache_path is not None and cache_path.is_file():
        delta_tbl = f"tmp_delta_pairs_{origin_col}"
        conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {delta_tbl} AS "
            f"SELECT c.block_res8, c.{origin_col}, c.s_lon, c.s_lat, c.target_res11, c.t_lon, c.t_lat, c.mode "
            f"FROM {v_cand} c ANTI JOIN read_parquet('{cache_path.as_posix()}') k "
            f"ON c.{origin_col} = k.{origin_col} AND c.target_res11 = k.target_res11 AND c.mode = k.mode"
        )
        n_delta = int((conn.execute(f"SELECT COUNT(*) FROM {delta_tbl}").fetchone() or (0,))[0])
        n_hits = max(0, n_total - n_delta)
        if n_delta == 0:
            return n_hits, 0, []
        delta_src = delta_tbl
    else:
        n_hits = 0
        n_delta = n_total
        delta_src = v_cand

    return n_hits, n_delta, build_sparse_delta_items_from_view(conn, delta_src, origin_col)


def coalesce_valhalla_r7_tasks(
    block_mode_items: List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]],
    src_step: int,
    tgt_step: int,
    parent_res: int,
) -> List[Tuple[str, List[Any], List[Tuple[int, float, float]]]]:
    """[REG-VAL-09] & [REG-VAL-11] Coalesces sibling block_res8 matrix items by parent H3 resolution."""
    p_res = int(parent_res)
    by_r7_mode: Dict[Tuple[int, str], List[Tuple[List[Any], List[Tuple[int, float, float]]]]] = {}
    for blk, mode, s_list, t_list in block_mode_items:
        if not s_list or not t_list:
            continue
        r7 = _h3_int_to_parent(int(blk), p_res) if int(blk) > 0 else int(blk)
        by_r7_mode.setdefault((r7, mode), []).append((s_list, t_list))

    tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]] = []
    max_pairs = max(1, src_step * tgt_step)
    for (_, mode), blk_items in by_r7_mode.items():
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
                tasks_spec.append((mode, cur_srcs, list(cur_tgts_map.values())))
                cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
        if cur_srcs:
            tasks_spec.append((mode, cur_srcs, list(cur_tgts_map.values())))
    tasks_spec.sort(key=lambda item: (-len(item[1]) * len(item[2]), item[0]))
    return tasks_spec


def upsert_edge_cache_atomic(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Path,
    delta_view: str,
    origin_col: str,
    rg_size: int,
    expected_contract: Dict[str, str],
    max_stored_tt_sec: int,
) -> int:
    """[REG-VAL-11], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomically merges and validates ZSTD edge cache."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with valhalla_cache_write_lock(cache_path.parent):
        tmp_path = cache_path.parent / f".{cache_path.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
        max_tt = int(max_stored_tt_sec)
        delta_sql = (
            f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, "
            f"LEAST({max_tt}, GREATEST(-1, travel_time_sec))::SMALLINT AS travel_time_sec, "
            f"GREATEST(-1, network_dist_m)::INTEGER AS network_dist_m FROM {delta_view}"
        )
        if cache_path.is_file():
            merged_sql = (
                f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, "
                f"travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m "
                f"FROM read_parquet('{cache_path.as_posix()}') UNION ALL {delta_sql}"
            )
        else:
            merged_sql = delta_sql

        dedup_sql = (
            f"WITH merged AS ({merged_sql}), "
            f"ranked AS (SELECT {origin_col}, target_res11, mode, travel_time_sec, network_dist_m, "
            f"row_number() OVER (PARTITION BY {origin_col}, target_res11, mode "
            f"ORDER BY CASE WHEN travel_time_sec >= 0 THEN 0 ELSE 1 END ASC, travel_time_sec ASC, network_dist_m ASC) AS rk "
            f"FROM merged) "
            f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, "
            f"travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m "
            f"FROM ranked WHERE rk = 1 ORDER BY {origin_col} ASC, target_res11 ASC, mode ASC"
        )
        try:
            conn.execute(
                f"COPY ({dedup_sql}) TO '{tmp_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
            )
            ParquetContractValidator.validate_file(
                conn, tmp_path, expected_contract, require_misc=False, rule_tag="[REG-VAL-11]"
            )
            row_cnt = int((conn.execute(f"SELECT COUNT(*) FROM read_parquet('{tmp_path.as_posix()}')").fetchone() or (0,))[0])
            os.replace(tmp_path, cache_path)
            return row_cnt
        except Exception as e:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] Atomic upsert failed for {cache_path}: {e}")
            raise RuntimeError(f"[REG-VAL-11] Atomic upsert failed for {cache_path}: {e}") from e


def bind_cached_edges_view(
    conn: duckdb.DuckDBPyConnection,
    view_name: str,
    cache_path: Path,
    origin_col: str,
) -> None:
    """[REG-VAL-11] & [GLOBAL-ARC-44] Binds Zero-RAM virtual view of cached edges scoped to current run candidates."""
    v_cand = f"v_cand_pairs_{origin_col}"
    conn.execute(
        f"CREATE OR REPLACE TEMP VIEW {view_name} AS "
        f"SELECT k.{origin_col}::BIGINT AS {origin_col}, k.target_res11::BIGINT AS target_res11, "
        f"k.mode::VARCHAR AS mode, k.travel_time_sec::SMALLINT AS travel_time_sec, "
        f"k.network_dist_m::INTEGER AS network_dist_m "
        f"FROM read_parquet('{cache_path.as_posix()}') k "
        f"SEMI JOIN {v_cand} c "
        f"ON k.{origin_col} = c.{origin_col} AND k.target_res11 = c.target_res11 AND k.mode = c.mode "
        f"WHERE k.travel_time_sec >= 0"
    )
