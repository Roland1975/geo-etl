# core/utils/execution/exec_valhalla_probe_cache.py

import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow as pa

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_h3_indexing import _LATLNG_TO_CELL
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache_sql import (
    bind_cached_edges_view,
    upsert_edge_cache_atomic,
)

logger = logging.getLogger(__name__)


def split_probe_cache_delta(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Path,
    probe_origins: List[Tuple[int, float, float]],
    hub_by_r9: Dict[int, Tuple[int, float, float]],
    default_hub_lat: float,
    default_hub_lon: float,
) -> Tuple[List[Tuple[int, int, int, float, int]], List[Tuple[int, float, float, int, float, float]]]:
    """[REG-VAL-11] Splits multimodal /route hub probes into cached hits and missing delta specs."""
    raw_def = _LATLNG_TO_CELL(float(default_hub_lat), float(default_hub_lon), 11)
    def_hub_r11 = raw_def if isinstance(raw_def, int) else int(str(raw_def), 16)
    req_specs: List[Tuple[int, float, float, int, float, float]] = []
    for r9, lon, lat in probe_origins:
        h_r11, h_lat, h_lon = hub_by_r9.get(r9, (def_hub_r11, default_hub_lat, default_hub_lon))
        req_specs.append((int(r9), float(lon), float(lat), int(h_r11), float(h_lat), float(h_lon)))

    if not req_specs or not cache_path.is_file():
        return [], req_specs

    conn.register(
        "v_probe_cache_req",
        pa.Table.from_pydict({
            "parent_res9": pa.array([s[0] for s in req_specs], type=pa.int64()),
            "hub_res11": pa.array([s[3] for s in req_specs], type=pa.int64()),
        }),
    )
    try:
        q_hits = (
            f"SELECT k.parent_res9, k.hub_res11, k.tt_transit_hub_s, k.tt_auto_hub_s, k.tc_vs_car_ratio, k.d_auto_m "
            f"FROM read_parquet('{cache_path.as_posix()}') k "
            f"SEMI JOIN v_probe_cache_req r ON k.parent_res9 = r.parent_res9 AND k.hub_res11 = r.hub_res11"
        )
        hit_map: Dict[Tuple[int, int], Tuple[int, int, int, float, int]] = {
            (int(r[0]), int(r[1])): (int(r[0]), int(r[2]), int(r[3]), float(r[4]), int(r[5]))
            for r in conn.execute(q_hits).fetchall()
        }
    finally:
        conn.unregister("v_probe_cache_req")
    cached_hits: List[Tuple[int, int, int, float, int]] = []
    missing_specs: List[Tuple[int, float, float, int, float, float]] = []
    for spec in req_specs:
        key = (spec[0], spec[3])
        if key in hit_map:
            row = hit_map[key]
            if row[2] > 0:
                cached_hits.append(row)
        else:
            missing_specs.append(spec)
    return cached_hits, missing_specs


def upsert_probe_cache_atomic(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Path,
    new_rows: List[Tuple[int, int, int, int, float, int]],
    rg_size: int,
    expected_contract: Dict[str, str],
    max_stored_tt_sec: int,
) -> int:
    """[REG-VAL-11], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomically merges and validates ZSTD probe cache."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with valhalla_cache_write_lock(cache_path.parent):
        tmp_path = cache_path.parent / f".{cache_path.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
        conn.register(
            "v_probe_cache_delta",
            pa.Table.from_pydict({
                "parent_res9": pa.array([r[0] for r in new_rows], type=pa.int64()),
                "hub_res11": pa.array([r[1] for r in new_rows], type=pa.int64()),
                "tt_transit_hub_s": pa.array([r[2] for r in new_rows], type=pa.int16()),
                "tt_auto_hub_s": pa.array([r[3] for r in new_rows], type=pa.int16()),
                "tc_vs_car_ratio": pa.array([r[4] for r in new_rows], type=pa.float64()),
                "d_auto_m": pa.array([r[5] for r in new_rows], type=pa.int32()),
            }),
        )
        max_tt = int(max_stored_tt_sec)
        delta_sql = (
            f"SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
            f"LEAST({max_tt}, GREATEST(-1, tt_transit_hub_s))::SMALLINT AS tt_transit_hub_s, "
            f"LEAST({max_tt}, GREATEST(-1, tt_auto_hub_s))::SMALLINT AS tt_auto_hub_s, "
            f"tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, GREATEST(-1, d_auto_m)::INTEGER AS d_auto_m "
            f"FROM v_probe_cache_delta"
        )
        if cache_path.is_file():
            merged_sql = (
                f"SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
                f"tt_transit_hub_s::SMALLINT AS tt_transit_hub_s, tt_auto_hub_s::SMALLINT AS tt_auto_hub_s, "
                f"tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, d_auto_m::INTEGER AS d_auto_m "
                f"FROM read_parquet('{cache_path.as_posix()}') UNION ALL {delta_sql}"
            )
        else:
            merged_sql = delta_sql

        dedup_sql = (
            f"WITH merged AS ({merged_sql}), "
            f"ranked AS (SELECT parent_res9, hub_res11, tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio, d_auto_m, "
            f"row_number() OVER (PARTITION BY parent_res9, hub_res11 "
            f"ORDER BY CASE WHEN tt_auto_hub_s > 0 THEN 0 ELSE 1 END ASC, "
            f"CASE WHEN tt_transit_hub_s > 0 THEN 0 ELSE 1 END ASC, tt_auto_hub_s ASC) AS rk FROM merged) "
            f"SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
            f"tt_transit_hub_s::SMALLINT AS tt_transit_hub_s, tt_auto_hub_s::SMALLINT AS tt_auto_hub_s, "
            f"tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, d_auto_m::INTEGER AS d_auto_m "
            f"FROM ranked WHERE rk = 1 ORDER BY parent_res9 ASC, hub_res11 ASC"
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
        finally:
            conn.unregister("v_probe_cache_delta")


def fetch_valhalla_block_batches(
    conn: duckdb.DuckDBPyConnection,
    srcs_tbl: str,
    orig_col: str,
    tgts_tbl: str,
) -> List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]]:
    """[REG-VAL-05] Reads flat source/target block tables via streaming fetchmany() and returns LPT-sorted modal batches."""
    srcs_by_blk: Dict[int, List[Tuple[int, float, float]]] = {}
    cur_s = conn.execute(f"SELECT block_res8, {orig_col}, lon, lat FROM {srcs_tbl}")
    while True:
        chunk_s = cur_s.fetchmany(50000)
        if not chunk_s:
            break
        for r in chunk_s:
            srcs_by_blk.setdefault(int(r[0]), []).append((int(r[1]), float(r[2]), float(r[3])))
    tgts_by_blk: Dict[int, Dict[str, List[Tuple[int, float, float]]]] = {}
    cur_t = conn.execute(
        f"SELECT block_res8, target_res11, lon, lat, elig_walk, elig_bike, elig_auto FROM {tgts_tbl}"
    )
    while True:
        chunk_t = cur_t.fetchmany(50000)
        if not chunk_t:
            break
        for r in chunk_t:
            blk, pt = int(r[0]), (int(r[1]), float(r[2]), float(r[3]))
            m_dict = tgts_by_blk.setdefault(blk, {"pedestrian": [], "bicycle": [], "auto": []})
            for idx_m, m_key in ((4, "pedestrian"), (5, "bicycle"), (6, "auto")):
                if bool(r[idx_m]):
                    m_dict[m_key].append(pt)
    batches = [(blk, s_list, tgts_by_blk[blk]) for blk, s_list in srcs_by_blk.items() if s_list and tgts_by_blk.get(blk)]
    batches.sort(key=lambda item: (-len(item[1]) * sum(len(v) for v in item[2].values()), item[0]))
    return batches


def finalize_valhalla_edge_cache_view(
    proc: Any,
    use_cache: bool,
    cache_path: Optional[Path],
    cache_info: Optional[Dict[str, Any]],
    chunks_dir: Optional[Path],
    origin_col: str,
    rg_size: int,
    contract: Dict[str, str],
    delta_view: str,
    raw_view: str,
    n_hits: int,
    n_delta: int,
    manifest_key: str,
    max_stored_tt_sec: int,
) -> Dict[str, Any]:
    """[REG-VAL-11] Atomically upserts Valhalla edge cache chunks and binds the raw view for SQL finalization."""
    stats: Dict[str, Any] = {}
    if use_cache and cache_path is not None and cache_info is not None:
        if chunks_dir is not None:
            had_prev = cache_path.is_file()
            proc.create_chunks_view(delta_view, chunks_dir)
            c_rows = upsert_edge_cache_atomic(
                proc.conn, cache_path, delta_view, origin_col, rg_size, contract, max_stored_tt_sec
            )
            stats[manifest_key] = {"rows": c_rows, "hits": n_hits, "delta": n_delta}
            if had_prev:
                bind_cached_edges_view(proc.conn, raw_view, cache_path, origin_col)
            else:
                proc.create_chunks_view(raw_view, chunks_dir)
        elif cache_path.is_file() and n_hits > 0:
            bind_cached_edges_view(proc.conn, raw_view, cache_path, origin_col)
        else:
            proc.create_empty_contract_relation(raw_view, contract, is_view=True)
    elif chunks_dir is not None:
        proc.create_chunks_view(raw_view, chunks_dir)
    return stats
