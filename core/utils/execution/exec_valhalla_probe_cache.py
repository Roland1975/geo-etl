# core/utils/execution/exec_valhalla_probe_cache.py

import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_h3_indexing import _LATLNG_TO_CELL
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache_sql import bind_cached_edges_view, upsert_edge_cache_atomic
from core.utils.execution.exec_valhalla_h3_coverage import parse_pinned_res6_scope
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename

logger = logging.getLogger(__name__)
_V2_DIR_HASH_RE = re.compile(r"__([0-9a-f]{8,})$")


def split_probe_cache_delta(
    conn: duckdb.DuckDBPyConnection,
    cache_path: Path,
    probe_origins: List[Tuple[int, float, float]],
    hub_by_r9: Dict[int, Tuple[int, float, float]],
    default_hub_lat: float,
    default_hub_lon: float,
    pinned_scope: Optional[Sequence[str]] = None,
) -> Tuple[List[Tuple[int, int, int, float, int]], List[Tuple[int, float, float, int, float, float]]]:
    """[REG-VAL-11] Splits multimodal /route hub probes into cached hits and missing delta specs."""
    raw_def = _LATLNG_TO_CELL(float(default_hub_lat), float(default_hub_lon), 11)
    def_hub_r11 = raw_def if isinstance(raw_def, int) else int(str(raw_def), 16)
    req_specs: List[Tuple[int, float, float, int, float, float]] = []
    for r9, lon, lat in probe_origins:
        h_r11, h_lat, h_lon = hub_by_r9.get(r9, (def_hub_r11, default_hub_lat, default_hub_lon))
        req_specs.append((int(r9), float(lon), float(lat), int(h_r11), float(h_lat), float(h_lon)))

    if not req_specs:
        return [], []

    src_expr: Optional[str] = None
    if cache_path.suffix == ".parquet":
        src_expr = f"read_parquet('{cache_path.as_posix()}')" if cache_path.is_file() else None
    elif list_h3_res6_partitions(cache_path):
        touched_tiles = sorted({f"{_h3_int_to_parent(s[0], 6):x}" for s in req_specs if s[0] > 0})
        eff_pin = parse_pinned_res6_scope(pinned_scope)
        src_expr, _ = resolve_partition_parquet_expr(cache_path, required_tiles=touched_tiles, pinned_scope=eff_pin or None)
    else:
        legacy_p = cache_path.with_suffix(".parquet")
        if legacy_p.is_file():
            src_expr = f"read_parquet('{legacy_p.as_posix()}')"

    if src_expr is None:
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
            f"FROM {src_expr} k "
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
    cache_layout: Optional[str] = None,
    short_hash: Optional[str] = None,
    pinned_scope: Optional[Sequence[str]] = None,
) -> int:
    """[REG-VAL-11], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomically merges and validates ZSTD probe cache (partitioned or legacy)."""
    legacy_p = cache_path if cache_path.suffix == ".parquet" else cache_path.with_suffix(".parquet")
    existing_parts = list_h3_res6_partitions(cache_path) if cache_path.suffix != ".parquet" else {}
    is_partitioned = cache_path.suffix != ".parquet" and (bool(existing_parts) or not legacy_p.is_file())
    lock_dir = cache_path.parent.parent.parent if cache_path.parent.parent.name == "profiles" else cache_path.parent
    pin_set = set(parse_pinned_res6_scope(pinned_scope))
    if not new_rows:
        if is_partitioned:
            return sum(int(pq.read_metadata(p).num_rows) for k, p in existing_parts.items() if (not pin_set or k in pin_set))
        return int(pq.read_metadata(legacy_p).num_rows) if legacy_p.is_file() else 0

    m_prof = _V2_DIR_HASH_RE.search(cache_path.parent.name)
    eff_hash = short_hash.strip().lower() if (short_hash and short_hash.strip()) else (m_prof.group(1) if m_prof else "")
    eff_layout = cache_layout or ("h3_res6_v2" if m_prof else "h3_res6_v1")
    batches_to_write: List[Tuple[Path, Optional[Path], List[Tuple[int, int, int, int, float, int]]]] = []
    if is_partitioned:
        cache_path.mkdir(parents=True, exist_ok=True)
        grouped: Dict[str, List[Tuple[int, int, int, int, float, int]]] = {}
        for r in new_rows:
            tile_hex = f"{_h3_int_to_parent(int(r[0]), 6):x}"
            grouped.setdefault(tile_hex, []).append(r)
        for t_hex, t_rows in sorted(grouped.items()):
            if pin_set and t_hex not in pin_set:
                logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Refused writing cache partition outside pinned_res6_scope: tile={t_hex}")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Refused writing cache partition outside pinned_res6_scope: tile={t_hex}")
            src_p = existing_parts.get(t_hex)
            target_p = (
                cache_path / format_h3_res6_partition_filename(t_hex, "transit_probes_res9", eff_hash)
                if (eff_layout == "h3_res6_v2" and len(eff_hash) >= 8)
                else (src_p if src_p is not None else cache_path / f"h3_res6={t_hex}.parquet")
            )
            batches_to_write.append((target_p, src_p, t_rows))
    else:
        legacy_p.parent.mkdir(parents=True, exist_ok=True)
        batches_to_write = [(legacy_p, legacy_p if legacy_p.is_file() else None, list(new_rows))]

    max_tt = int(max_stored_tt_sec)
    with valhalla_cache_write_lock(lock_dir):
        for target_p, src_p, target_rows in batches_to_write:
            tmp_path = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}.{time.time_ns()}.parquet"
            delta_sql = (
                f"SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
                f"LEAST({max_tt}, GREATEST(-1, tt_transit_hub_s))::SMALLINT AS tt_transit_hub_s, "
                f"LEAST({max_tt}, GREATEST(-1, tt_auto_hub_s))::SMALLINT AS tt_auto_hub_s, "
                f"tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, GREATEST(-1, d_auto_m)::INTEGER AS d_auto_m "
                f"FROM v_probe_cache_delta"
            )
            read_p = src_p if (src_p is not None and src_p.is_file()) else (target_p if target_p.is_file() else None)
            if read_p is not None:
                merged_sql = (
                    f"SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
                    f"tt_transit_hub_s::SMALLINT AS tt_transit_hub_s, tt_auto_hub_s::SMALLINT AS tt_auto_hub_s, "
                    f"tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, d_auto_m::INTEGER AS d_auto_m "
                    f"FROM read_parquet('{read_p.as_posix()}', hive_partitioning=false) UNION ALL {delta_sql}"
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
            conn.register(
                "v_probe_cache_delta",
                pa.Table.from_pydict({
                    "parent_res9": pa.array([r[0] for r in target_rows], type=pa.int64()),
                    "hub_res11": pa.array([r[1] for r in target_rows], type=pa.int64()),
                    "tt_transit_hub_s": pa.array([r[2] for r in target_rows], type=pa.int32()),
                    "tt_auto_hub_s": pa.array([r[3] for r in target_rows], type=pa.int32()),
                    "tc_vs_car_ratio": pa.array([r[4] for r in target_rows], type=pa.float64()),
                    "d_auto_m": pa.array([r[5] for r in target_rows], type=pa.int32()),
                }),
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
            finally:
                conn.unregister("v_probe_cache_delta")
        if is_partitioned:
            return sum(int(pq.read_metadata(p).num_rows) for k, p in list_h3_res6_partitions(cache_path).items() if (not pin_set or k in pin_set))
        return int(pq.read_metadata(legacy_p).num_rows) if legacy_p.is_file() else 0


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
        pin_scope = parse_pinned_res6_scope(proc.config["global.pinned_res6_scope"]) if (hasattr(proc, "config") and "global.pinned_res6_scope" in proc.config) else []
        has_cache = (
            cache_path.is_file()
            if cache_path.suffix == ".parquet"
            else (bool(list_h3_res6_partitions(cache_path)) or cache_path.with_suffix(".parquet").is_file())
        )
        if chunks_dir is not None:
            had_prev = has_cache
            proc.create_chunks_view(delta_view, chunks_dir)
            c_layout = str(cache_info.get("cache_layout", "")).strip() or None
            c_hash = str(cache_info.get("tiles_hash") or cache_info.get("fingerprint") or "").strip() or None
            c_rows = upsert_edge_cache_atomic(
                proc.conn, cache_path, delta_view, origin_col, rg_size, contract, max_stored_tt_sec,
                cache_layout=c_layout, short_hash=c_hash, pinned_scope=pin_scope or None,
            )
            entry: Dict[str, Any] = {"rows": c_rows, "hits": n_hits, "delta": n_delta}
            if cache_path.suffix != ".parquet":
                parts = list_h3_res6_partitions(cache_path)
                if parts:
                    entry["dir"] = cache_path.name
                    entry["partitions_count"] = len(parts)
            stats[manifest_key] = entry
            if had_prev:
                bind_cached_edges_view(proc.conn, raw_view, cache_path, origin_col, pinned_scope=pin_scope or None)
            else:
                proc.create_chunks_view(raw_view, chunks_dir)
        elif has_cache and n_hits > 0:
            bind_cached_edges_view(proc.conn, raw_view, cache_path, origin_col, pinned_scope=pin_scope or None)
        else:
            proc.create_empty_contract_relation(raw_view, contract, is_view=True)
    elif chunks_dir is not None:
        proc.create_chunks_view(raw_view, chunks_dir)
    return stats
