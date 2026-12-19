# core/utils/execution/exec_valhalla_habitable_index.py

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

import h3.api.basic_int as h3_int
import pyarrow as pa
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)

_H3_RES6_HEX_RE = re.compile(r"^[0-9a-f]{15}$")
_ALLOWED_ORIGIN_RES = frozenset({7, 8, 9, 10})
_SPAWN_THREAD_CAP_ENV_VARS: Tuple[str, ...] = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)

__all__ = ["preload_habitable_origins_by_res6", "spawn_thread_cap_env", "init_polyfill_worker_threads", "terminate_spawn_pool_workers"]


def preload_habitable_origins_by_res6(
    habitable_origins_parquet: Path,
    resolutions: Sequence[int] = (7, 8, 9, 10),
    required_tiles: Optional[Sequence[str]] = None,
) -> Dict[str, Dict[int, List[Tuple[int, float, float]]]]:
    """[REG-VAL-12] Pre-indexes Overture v3 habitable origins in a single Parquet read keyed by H3 Res 6 hex tile."""
    norm_res: List[int] = []
    for r in resolutions:
        if isinstance(r, bool) or not isinstance(r, int) or r not in _ALLOWED_ORIGIN_RES:
            logger.error(f"[REG-VAL-12] Unsupported H3 origin resolution in preload_habitable_origins_by_res6: {r!r}")
            raise ValueError(f"[REG-VAL-12] Unsupported H3 origin resolution in preload_habitable_origins_by_res6: {r!r}")
        if r not in norm_res:
            norm_res.append(r)
    if not norm_res:
        logger.error("[REG-VAL-12] Empty resolutions sequence provided to preload_habitable_origins_by_res6.")
        raise ValueError("[REG-VAL-12] Empty resolutions sequence provided to preload_habitable_origins_by_res6.")

    pq_path = Path(habitable_origins_parquet)
    if not pq_path.is_file():
        logger.error(f"[REG-VAL-12] Missing habitable origins Parquet: {pq_path}")
        raise FileNotFoundError(f"[REG-VAL-12] Missing habitable origins Parquet: {pq_path}")

    req_int_set: Optional[Set[int]] = None
    req_ints: Optional[List[int]] = None
    sets_by_r6: Dict[int, Dict[int, Set[int]]] = {}
    if required_tiles is not None:
        if len(required_tiles) == 0:
            return {}
        req_int_set = set()
        for raw_t in required_tiles:
            if not isinstance(raw_t, str):
                logger.error(f"[REG-VAL-12] Expected H3 Res 6 hex string in required_tiles, got {type(raw_t).__name__}.")
                raise ValueError(f"[REG-VAL-12] Expected H3 Res 6 hex string in required_tiles, got {type(raw_t).__name__}.")
            norm = raw_t.strip().lower()
            if not _H3_RES6_HEX_RE.match(norm):
                logger.error(f"[REG-VAL-12] Invalid H3 Res 6 hex format in required_tiles: {raw_t!r}")
                raise ValueError(f"[REG-VAL-12] Invalid H3 Res 6 hex format in required_tiles: {raw_t!r}")
            tile_int = int(h3_int.str_to_int(norm))
            if not h3_int.is_valid_cell(tile_int) or h3_int.get_resolution(tile_int) != 6:
                logger.error(f"[REG-VAL-12] Invalid or non-Res-6 H3 cell in required_tiles: {raw_t!r}")
                raise ValueError(f"[REG-VAL-12] Invalid or non-Res-6 H3 cell in required_tiles: {raw_t!r}")
            req_int_set.add(tile_int)
        req_ints = sorted(req_int_set)
        sets_by_r6 = {t_int: {r: set() for r in norm_res} for t_int in req_ints}

    schema_cols = set(pq.read_schema(pq_path.as_posix()).names)
    direct_cols = [f"h3_res{res}" for res in norm_res]
    if "h3_res6" in schema_cols and all(c in schema_cols for c in direct_cols):
        flt = [("h3_res6", "in", req_ints)] if req_ints is not None else None
        tbl = pq.read_table(pq_path.as_posix(), columns=["h3_res6", *direct_cols], filters=flt)
        for batch in tbl.to_batches():
            r6_vals = batch.column(0).to_pylist()
            res_cols = [batch.column(i + 1).to_pylist() for i in range(len(norm_res))]
            for row_idx, r6_v in enumerate(r6_vals):
                if r6_v is None: continue
                r6_int = int(r6_v)
                t_map = sets_by_r6.get(r6_int) if req_int_set is not None else sets_by_r6.setdefault(r6_int, {r: set() for r in norm_res})
                if t_map is None: continue
                for res_i, res in enumerate(norm_res):
                    cv = res_cols[res_i][row_idx]
                    if cv is not None: t_map[res].add(int(cv))
    else:
        src_col = "origin_res11" if "origin_res11" in schema_cols else ("h3_res12" if "h3_res12" in schema_cols else "")
        if not src_col:
            logger.error(f"[REG-VAL-12] Habitable origins Parquet {pq_path} missing required H3 columns (found: {sorted(schema_cols)}).")
            raise ValueError(f"[REG-VAL-12] Habitable origins Parquet {pq_path} missing required H3 columns (found: {sorted(schema_cols)}).")
        tbl = pq.read_table(pq_path.as_posix(), columns=[src_col])
        for batch in tbl.to_batches():
            for v in batch.column(0).to_pylist():
                if v is None: continue
                iv = int(v)
                r6_int = int(h3_int.cell_to_parent(iv, 6))
                t_map = sets_by_r6.get(r6_int) if req_int_set is not None else sets_by_r6.setdefault(r6_int, {r: set() for r in norm_res})
                if t_map is None: continue
                for res in norm_res:
                    t_map[res].add(int(h3_int.cell_to_parent(iv, res)))

    return {
        t_hex: {
            res: [(cell_int, float(lat), float(lon)) for cell_int in sorted(res_map[res]) for lat, lon in (h3_int.cell_to_latlng(cell_int),)]
            for res in norm_res
        }
        for t_hex, res_map in sorted((f"{k:x}", v) for k, v in sets_by_r6.items())
    }


@contextmanager
def spawn_thread_cap_env() -> Iterator[None]:
    """[REG-VAL-12] [GLOBAL-ARC-48] Caps BLAS/OpenMP thread env vars to '1' around spawn ProcessPoolExecutor lifecycle."""
    prev: Dict[str, Optional[str]] = {k: os.environ.get(k) for k in _SPAWN_THREAD_CAP_ENV_VARS}
    for k in _SPAWN_THREAD_CAP_ENV_VARS: os.environ[k] = "1"
    try: yield
    finally:
        for k, old in prev.items():
            if old is None: os.environ.pop(k, None)
            else: os.environ[k] = old


def init_polyfill_worker_threads() -> None:
    """[REG-VAL-12] [GLOBAL-ARC-48] Spawn ProcessPoolExecutor initializer pinning PyArrow CPU & I/O threads to 1."""
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)


def terminate_spawn_pool_workers(pool: Any, grace_sec: float = 2.0) -> int:
    """[GLOBAL-ARC-48] [GLOBAL-ARC-27] Terminates live spawn pool workers cleanly before shutdown(wait=False)."""
    procs_map = getattr(pool, "_processes", None)
    if not isinstance(procs_map, dict) or not procs_map:
        return 0
    procs = list(procs_map.values())
    terminated = 0
    for proc in procs:
        try:
            if proc is not None and proc.is_alive():
                proc.terminate()
                terminated += 1
        except (OSError, ValueError, RuntimeError):
            continue
    deadline = time.monotonic() + max(0.0, float(grace_sec))
    for proc in procs:
        try:
            if proc is not None and proc.is_alive():
                proc.join(timeout=max(0.0, deadline - time.monotonic()))
        except (OSError, ValueError, RuntimeError):
            continue
    for proc in procs:
        try:
            if proc is not None and proc.is_alive():
                proc.kill()
                proc.join(timeout=0.5)
        except (OSError, ValueError, RuntimeError):
            continue
    return terminated
