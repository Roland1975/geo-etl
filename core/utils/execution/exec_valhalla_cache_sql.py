# core/utils/execution/exec_valhalla_cache_sql.py

import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_h3_coverage import parse_pinned_res6_scope
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_isochrone_mask import apply_sparse_isochrone_prefilter, build_sparse_delta_items_from_view
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename

logger = logging.getLogger(__name__)
_V2_DIR_HASH_RE = re.compile(r"__([0-9a-f]{8,})$")


def split_edge_cache_delta(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Optional[Path],
    origin_col: str,
    srcs_tbl: str,
    tgts_tbl: str,
    skip_self_loop: bool,
    iso_prefilter_cfg: Optional[Dict[str, Any]] = None,
    pinned_scope: Optional[Sequence[str]] = None,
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

    cache_expr: Optional[str] = None
    if cache_path is not None:
        if cache_path.suffix == ".parquet":
            cache_expr = f"read_parquet('{cache_path.as_posix()}')" if cache_path.is_file() else None
        else:
            conn.execute(_H3_PARENT_MACRO_SQL)
            r6_tbl = f"tmp_touched_r6_{origin_col}"
            conn.execute(
                f"CREATE OR REPLACE TEMP TABLE {r6_tbl} AS "
                f"SELECT DISTINCT h3_to_parent_macro({origin_col}, 6) AS r6 FROM {srcs_tbl} WHERE {origin_col} > 0"
            )
            touched_tiles = sorted({f"{int(r[0]):x}" for r in conn.execute(f"SELECT r6 FROM {r6_tbl}").fetchall() if r and r[0]})
            eff_pin = parse_pinned_res6_scope(pinned_scope) if pinned_scope is not None else (
                parse_pinned_res6_scope(iso_prefilter_cfg["global.pinned_res6_scope"])
                if (iso_prefilter_cfg is not None and "global.pinned_res6_scope" in iso_prefilter_cfg) else []
            )
            if list_h3_res6_partitions(cache_path):
                cache_expr, _ = resolve_partition_parquet_expr(cache_path, required_tiles=touched_tiles, pinned_scope=eff_pin or None)
            else:
                legacy_p = cache_path.with_suffix(".parquet")
                if legacy_p.is_file():
                    cache_expr = f"read_parquet('{legacy_p.as_posix()}')"

    if cache_expr is not None:
        delta_tbl = f"tmp_delta_pairs_{origin_col}"
        conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {delta_tbl} AS "
            f"SELECT c.block_res8, c.{origin_col}, c.s_lon, c.s_lat, c.target_res11, c.t_lon, c.t_lat, c.mode "
            f"FROM {v_cand} c ANTI JOIN {cache_expr} k "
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

    items = build_sparse_delta_items_from_view(conn, delta_src, origin_col)
    if cache_expr is not None:
        conn.execute(f"DROP TABLE IF EXISTS {delta_tbl}")
    return n_hits, n_delta, items


def coalesce_valhalla_r7_tasks(
    block_mode_items: List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]],
    src_step: int, tgt_step: int, parent_res: int, max_eff_src_step: Optional[int] = None,
) -> List[Tuple[str, List[Any], List[Tuple[int, float, float]]]]:
    """[REG-VAL-09] & [REG-VAL-11] Coalesces sibling block_res8 matrix items by parent H3 resolution."""
    if max_eff_src_step is not None and int(max_eff_src_step) < 1:
        raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] max_eff_src_step must be >= 1, got {max_eff_src_step}.")
    p_res = int(parent_res)
    by_r7_mode: Dict[Tuple[int, str], List[Tuple[List[Any], List[Tuple[int, float, float]]]]] = {}
    for blk, mode, s_list, t_list in block_mode_items:
        if not s_list or not t_list:
            continue
        r7 = _h3_int_to_parent(int(blk), p_res) if int(blk) > 0 else int(blk)
        by_r7_mode.setdefault((r7, mode), []).append((s_list, t_list))

    tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]] = []
    max_pairs, eff_cap = max(1, src_step * tgt_step), max(1, src_step, int(max_eff_src_step) if max_eff_src_step is not None else src_step * 2)
    for (_, mode), blk_items in by_r7_mode.items():
        cur_srcs: List[Any] = []
        cur_tgts_map: Dict[int, Tuple[int, float, float]] = {}
        for s_list, t_list in blk_items:
            if not cur_srcs:
                cur_srcs, cur_tgts_map = list(s_list), {pt[0]: pt for pt in t_list}
                continue
            union_tgts = {**cur_tgts_map, **{pt[0]: pt for pt in t_list}}
            if len(union_tgts) <= tgt_step and (len(cur_srcs) + len(s_list)) <= eff_cap and (len(cur_srcs) + len(s_list)) * len(union_tgts) <= max_pairs:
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
    cache_layout: Optional[str] = None,
    short_hash: Optional[str] = None,
    pinned_scope: Optional[Sequence[str]] = None,
) -> int:
    """[REG-VAL-11], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomically merges and validates ZSTD edge cache (partitioned or legacy)."""
    legacy_p = cache_path if cache_path.suffix == ".parquet" else cache_path.with_suffix(".parquet")
    existing_parts = list_h3_res6_partitions(cache_path) if cache_path.suffix != ".parquet" else {}
    is_partitioned = cache_path.suffix != ".parquet" and (bool(existing_parts) or not legacy_p.is_file())
    lock_dir = cache_path.parent.parent.parent if cache_path.parent.parent.name == "profiles" else cache_path.parent
    table_kind = "edges_res11" if (cache_path.name == "edges_res11_cache" or origin_col == "origin_res11") else "macro_edges_res9"
    m_dir = _V2_DIR_HASH_RE.search(lock_dir.name)
    eff_hash = short_hash.strip().lower() if (short_hash and short_hash.strip()) else (m_dir.group(1) if m_dir else "")
    eff_layout = cache_layout or ("h3_res6_v2" if m_dir else "h3_res6_v1")
    pin_set = set(parse_pinned_res6_scope(pinned_scope))
    targets: List[Tuple[Path, Optional[Path], str]] = []
    if is_partitioned:
        cache_path.mkdir(parents=True, exist_ok=True)
        conn.execute(_H3_PARENT_MACRO_SQL)
        touched_r6 = [
            int(r[0])
            for r in conn.execute(
                f"SELECT DISTINCT h3_to_parent_macro({origin_col}, 6) AS r6 "
                f"FROM {delta_view} WHERE {origin_col} > 0 ORDER BY r6 ASC"
            ).fetchall()
            if r and r[0]
        ]
        for r6 in touched_r6:
            t_hex = f"{r6:x}"
            if pin_set and t_hex not in pin_set:
                logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Refused writing cache partition outside pinned_res6_scope: tile={t_hex}")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Refused writing cache partition outside pinned_res6_scope: tile={t_hex}")
            src_p = existing_parts.get(t_hex)
            target_p = (
                cache_path / format_h3_res6_partition_filename(t_hex, table_kind, eff_hash)
                if (eff_layout == "h3_res6_v2" and len(eff_hash) >= 8)
                else (src_p if src_p is not None else cache_path / f"h3_res6={t_hex}.parquet")
            )
            targets.append((target_p, src_p, f" WHERE h3_to_parent_macro({origin_col}, 6) = {r6}"))
    else:
        legacy_p.parent.mkdir(parents=True, exist_ok=True)
        targets = [(legacy_p, legacy_p if legacy_p.is_file() else None, "")]

    max_tt = int(max_stored_tt_sec)
    with valhalla_cache_write_lock(lock_dir):
        for target_p, src_p, where_sql in targets:
            tmp_path = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
            delta_sql = (
                f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, "
                f"LEAST({max_tt}, GREATEST(-1, travel_time_sec))::SMALLINT AS travel_time_sec, "
                f"GREATEST(-1, network_dist_m)::INTEGER AS network_dist_m FROM {delta_view}{where_sql}"
            )
            read_p = src_p if (src_p is not None and src_p.is_file()) else (target_p if target_p.is_file() else None)
            if read_p is not None:
                merged_sql = (
                    f"SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, "
                    f"travel_time_sec::SMALLINT AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m "
                    f"FROM read_parquet('{read_p.as_posix()}', hive_partitioning=false) UNION ALL {delta_sql}"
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
                os.replace(tmp_path, target_p)
            except Exception as e:
                tmp_path.unlink(missing_ok=True)
                logger.error(f"[REG-VAL-11] Atomic upsert failed for {target_p}: {e}")
                raise RuntimeError(f"[REG-VAL-11] Atomic upsert failed for {target_p}: {e}") from e
        if is_partitioned:
            return sum(int(pq.read_metadata(p).num_rows) for k, p in list_h3_res6_partitions(cache_path).items() if (not pin_set or k in pin_set))
        return int(pq.read_metadata(legacy_p).num_rows) if legacy_p.is_file() else 0


def bind_cached_edges_view(
    conn: duckdb.DuckDBPyConnection,
    view_name: str,
    cache_path: Path,
    origin_col: str,
    pinned_scope: Optional[Sequence[str]] = None,
) -> None:
    """[REG-VAL-11] & [GLOBAL-ARC-44] Binds Zero-RAM virtual view of cached edges scoped to current run candidates."""
    v_cand = f"v_cand_pairs_{origin_col}"
    cache_expr: Optional[str] = None
    if cache_path.suffix == ".parquet":
        cache_expr = f"read_parquet('{cache_path.as_posix()}')" if cache_path.is_file() else None
    else:
        conn.execute(_H3_PARENT_MACRO_SQL)
        r6_tbl = f"tmp_touched_r6_{origin_col}"
        has_r6 = bool(
            conn.execute(f"SELECT 1 FROM duckdb_tables() WHERE table_name = '{r6_tbl}' AND temporary").fetchone()
        )
        r6_q = (
            f"SELECT r6 FROM {r6_tbl}"
            if has_r6
            else f"SELECT DISTINCT h3_to_parent_macro({origin_col}, 6) FROM {v_cand} WHERE {origin_col} > 0"
        )
        touched_tiles = sorted({
            f"{int(r[0]):x}" for r in conn.execute(r6_q).fetchall() if r and r[0]
        })
        if list_h3_res6_partitions(cache_path):
            cache_expr, _ = resolve_partition_parquet_expr(cache_path, required_tiles=touched_tiles, pinned_scope=parse_pinned_res6_scope(pinned_scope) or None)
        else:
            legacy_p = cache_path.with_suffix(".parquet")
            if legacy_p.is_file():
                cache_expr = f"read_parquet('{legacy_p.as_posix()}')"
    if cache_expr is None:
        conn.execute(
            f"CREATE OR REPLACE TEMP VIEW {view_name} AS "
            f"SELECT NULL::BIGINT AS {origin_col}, NULL::BIGINT AS target_res11, NULL::VARCHAR AS mode, "
            f"NULL::SMALLINT AS travel_time_sec, NULL::INTEGER AS network_dist_m WHERE FALSE"
        )
        return
    conn.execute(
        f"CREATE OR REPLACE TEMP VIEW {view_name} AS "
        f"SELECT k.{origin_col}::BIGINT AS {origin_col}, k.target_res11::BIGINT AS target_res11, "
        f"k.mode::VARCHAR AS mode, k.travel_time_sec::SMALLINT AS travel_time_sec, "
        f"k.network_dist_m::INTEGER AS network_dist_m "
        f"FROM {cache_expr} k "
        f"SEMI JOIN {v_cand} c "
        f"ON k.{origin_col} = c.{origin_col} AND k.target_res11 = c.target_res11 AND k.mode = c.mode "
        f"WHERE k.travel_time_sec >= 0"
    )
