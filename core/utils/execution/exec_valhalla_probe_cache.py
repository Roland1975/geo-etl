# core/utils/execution/exec_valhalla_probe_cache.py
# VERSION ID: 01

import logging
import os
from pathlib import Path
import time
from typing import Dict, List, Tuple
import duckdb
import pyarrow as pa

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_h3_indexing import _LATLNG_TO_CELL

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
    q_hits = (
        f"SELECT k.parent_res9, k.hub_res11, k.tt_transit_hub_s, k.tt_auto_hub_s, k.tc_vs_car_ratio, k.d_auto_m "
        f"FROM read_parquet('{cache_path.as_posix()}') k "
        f"SEMI JOIN v_probe_cache_req r ON k.parent_res9 = r.parent_res9 AND k.hub_res11 = r.hub_res11"
    )
    hit_map: Dict[Tuple[int, int], Tuple[int, int, int, float, int]] = {
        (int(r[0]), int(r[1])): (int(r[0]), int(r[2]), int(r[3]), float(r[4]), int(r[5]))
        for r in conn.execute(q_hits).fetchall()
    }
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
) -> int:
    """[REG-VAL-11], [GLOBAL-ARC-43] & [GLOBAL-ARC-50] Atomically merges and validates ZSTD probe cache."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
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
    delta_sql = (
        "SELECT parent_res9::BIGINT AS parent_res9, hub_res11::BIGINT AS hub_res11, "
        "LEAST(32000, GREATEST(-1, tt_transit_hub_s))::SMALLINT AS tt_transit_hub_s, "
        "LEAST(32000, GREATEST(-1, tt_auto_hub_s))::SMALLINT AS tt_auto_hub_s, "
        "tc_vs_car_ratio::DOUBLE AS tc_vs_car_ratio, GREATEST(-1, d_auto_m)::INTEGER AS d_auto_m "
        "FROM v_probe_cache_delta"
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
