# core/utils/execution/exec_wide12_radial_borders.py

from contextlib import ExitStack
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
import duckdb
import numpy as np
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)

__all__ = [
    "compute_effective_radial_delta_max",
    "export_tier_border_parquets",
    "finalize_tier_border_parquets",
    "query_tier_border_window_deltas",
]


def compute_effective_radial_delta_max(
    origin_res: int,
    r_res_m: float,
    v_eff_mps: float,
    mode: str,
    oneway_detour_factor: float,
    min_origin_res: int,
    max_delta_sec: float,
) -> float:
    """[REG-WIDE-01] Computes bounded symmetric radial offset half-band (0.0 below min_origin_res, capped at max_delta_sec)."""
    if r_res_m < 0.0 or v_eff_mps <= 0.0 or oneway_detour_factor < 1.0 or max_delta_sec < 0.0:
        logger.error(
            f"[REG-WIDE-01] Invalid radial offset parameters: r_res_m={r_res_m}, "
            f"v_eff_mps={v_eff_mps}, oneway_detour_factor={oneway_detour_factor}, max_delta_sec={max_delta_sec}"
        )
        raise ValueError(
            f"[REG-WIDE-01] Invalid radial offset parameters: r_res_m={r_res_m}, "
            f"v_eff_mps={v_eff_mps}, oneway_detour_factor={oneway_detour_factor}, max_delta_sec={max_delta_sec}"
        )
    if int(origin_res) < int(min_origin_res) or float(max_delta_sec) <= 0.0:
        return 0.0
    raw_delta = (float(r_res_m) / float(v_eff_mps)) * (float(oneway_detour_factor) if mode == "auto" else 1.0)
    return min(raw_delta, float(max_delta_sec))


def export_tier_border_parquets(
    conn: duckdb.DuckDBPyConnection,
    borders_dir: Path,
    tier_idx: int,
    target_res: int,
    c_mins: Sequence[int],
    delta_max_s: float,
    rg_size: int,
    stream_state: Optional[Dict[str, Any]] = None,
    tgt_single_table: Optional[str] = None,
) -> Dict[str, Any]:
    """[REG-WIDE-01] [GLOBAL-ARC-43] Streams sorted ZSTD single/multi border-band Parquets per tier (mono-batch or multi-batch)."""
    d_max = float(delta_max_s)
    if d_max <= 0.0 or not c_mins:
        return stream_state if stream_state is not None else finalize_tier_border_parquets({})
    band_e = " OR ".join(f"(e.t_hat_s > {c * 60.0 - d_max} AND e.t_hat_s <= {c * 60.0 + d_max})" for c in c_mins)
    band_m = " OR ".join(f"(MIN(e.t_hat_s) > {c * 60.0 - d_max} AND MIN(e.t_hat_s) <= {c * 60.0 + d_max})" for c in c_mins)
    eff_rg = max(1, min(int(rg_size), 50_000))
    single_semi = (
        f"SEMI JOIN {tgt_single_table} t ON t.target_h3 = e.target_h3"
        if tgt_single_table else
        f"SEMI JOIN tmp_wide12_tgt_single_agg t ON t.target_res = {target_res} AND t.target_h3 = e.target_h3"
    )
    single_sql = (
        f"SELECT e.origin_h3::BIGINT AS origin_h3, e.target_h3::BIGINT AS target_h3, "
        f"e.t_hat_s::DOUBLE AS t_hat_s, e.ux::DOUBLE AS ux, e.uy::DOUBLE AS uy "
        f"FROM tmp_wide12_tier_edges e {single_semi} "
        f"WHERE e.origin_h3 > 0 AND ({band_e}) ORDER BY e.origin_h3 ASC, e.target_h3 ASC"
    )
    multi_sql = (
        f"WITH m_min AS (SELECT e.origin_h3, m.slug_idx, m.entity_idx, MAX(m.entity_weight)::INTEGER AS entity_weight, "
        f"MIN(e.t_hat_s)::DOUBLE AS min_t_hat_s FROM tmp_wide12_tier_edges e JOIN tmp_wide12_tgt_multi_ent m "
        f"ON m.target_res = {target_res} AND e.target_h3 = m.target_h3 WHERE e.origin_h3 > 0 GROUP BY 1, 2, 3 HAVING ({band_m})) "
        f"SELECT mm.origin_h3::BIGINT AS origin_h3, mm.slug_idx::SMALLINT AS slug_idx, mm.entity_idx::INTEGER AS entity_idx, "
        f"mm.entity_weight::INTEGER AS entity_weight, mm.min_t_hat_s::DOUBLE AS min_t_hat_s, e.t_hat_s::DOUBLE AS t_hat_s, "
        f"e.ux::DOUBLE AS ux, e.uy::DOUBLE AS uy FROM m_min mm JOIN tmp_wide12_tgt_multi_ent m "
        f"ON m.target_res = {target_res} AND m.slug_idx = mm.slug_idx AND m.entity_idx = mm.entity_idx "
        f"JOIN tmp_wide12_tier_edges e ON e.origin_h3 = mm.origin_h3 AND e.target_h3 = m.target_h3 "
        f"WHERE ({band_e}) ORDER BY mm.origin_h3 ASC, mm.slug_idx ASC, mm.entity_idx ASC"
    )
    state: Dict[str, Any] = stream_state if stream_state is not None else {}
    try:
        for kind, pq_path, select_sql in (
            ("single", borders_dir / f"border_single_t{tier_idx}.parquet", single_sql),
            ("multi", borders_dir / f"border_multi_t{tier_idx}.parquet", multi_sql),
        ):
            entry = state.setdefault(kind, {"path": pq_path, "writer": None, "rows": 0, "min_o": None, "max_o": None})
            reader = conn.execute(select_sql).to_arrow_reader(batch_size=eff_rg)
            for batch in reader:
                if batch.num_rows <= 0:
                    continue
                if entry["writer"] is None:
                    entry["writer"] = pq.ParquetWriter(
                        pq_path.as_posix(), batch.schema, compression="ZSTD", compression_level=1
                    )
                entry["writer"].write_batch(batch)
                entry["rows"] += int(batch.num_rows)
                b_min = int(batch.column(0)[0].as_py())
                b_max = int(batch.column(0)[batch.num_rows - 1].as_py())
                entry["min_o"] = b_min if entry["min_o"] is None else min(int(entry["min_o"]), b_min)
                entry["max_o"] = b_max if entry["max_o"] is None else max(int(entry["max_o"]), b_max)
    except Exception as exc:
        if stream_state is None:
            finalize_tier_border_parquets(state)
        logger.error(f"[REG-WIDE-01] [GLOBAL-ARC-43] Failed streaming border Parquet for tier {tier_idx}: {exc}")
        raise RuntimeError(f"[REG-WIDE-01] [GLOBAL-ARC-43] Failed streaming border Parquet for tier {tier_idx}: {exc}") from exc
    if stream_state is not None:
        return stream_state
    return finalize_tier_border_parquets(state)


def finalize_tier_border_parquets(stream_state: Dict[str, Any]) -> Dict[str, Any]:
    """[REG-WIDE-01] [GLOBAL-ARC-43] Closes open ZSTD border ParquetWriters and extracts O(1) row-group min/max origin_h3 metadata."""
    res: Dict[str, Any] = {
        "single_path": None, "single_min_o": 0, "single_max_o": 0, "has_border_single": False,
        "multi_path": None, "multi_min_o": 0, "multi_max_o": 0, "has_border_multi": False,
    }
    try:
        with ExitStack() as stack:
            for kind in ("single", "multi"):
                if kind in stream_state and stream_state[kind]["writer"] is not None:
                    writer = stream_state[kind]["writer"]
                    stream_state[kind]["writer"] = None
                    stack.callback(writer.close)
    except Exception as exc:
        logger.error(f"[REG-WIDE-01] [GLOBAL-ARC-43] Failed closing border ParquetWriter: {exc}")
        raise RuntimeError(f"[REG-WIDE-01] [GLOBAL-ARC-43] Failed closing border ParquetWriter: {exc}") from exc
    for kind in ("single", "multi"):
        if kind not in stream_state:
            continue
        entry = stream_state[kind]
        pq_path = Path(entry["path"])
        if int(entry["rows"]) <= 0 or not pq_path.is_file():
            pq_path.unlink(missing_ok=True)
            continue
        pq_meta = pq.read_metadata(pq_path.as_posix())
        if pq_meta.num_rows <= 0:
            pq_path.unlink(missing_ok=True)
            continue
        min_vals: List[int] = []
        max_vals: List[int] = []
        for rg_i in range(pq_meta.num_row_groups):
            col_m = pq_meta.row_group(rg_i).column(0)
            if col_m.is_stats_set and col_m.statistics is not None and col_m.statistics.has_min_max:
                min_vals.append(int(col_m.statistics.min))
                max_vals.append(int(col_m.statistics.max))
        if len(min_vals) == pq_meta.num_row_groups and min_vals:
            min_o, max_o = min(min_vals), max(max_vals)
        else:
            min_o = int(entry["min_o"]) if entry["min_o"] is not None else 0
            max_o = int(entry["max_o"]) if entry["max_o"] is not None else 0
        res[f"{kind}_path"] = pq_path
        res[f"{kind}_min_o"] = min_o
        res[f"{kind}_max_o"] = max_o
        res[f"has_border_{kind}"] = True
    return res


def query_tier_border_window_deltas(
    conn: duckdb.DuckDBPyConnection,
    start_idx: int,
    end_idx: int,
    win_size: int,
    o_res: int,
    t_res: int,
    meta: Dict[str, Any],
    num_slugs: int,
    orig_vec: Optional[np.ndarray] = None,
    precomputed_win_table: Optional[str] = None,
    tgt_single_table: Optional[str] = None,
) -> Dict[int, np.ndarray]:
    """[REG-WIDE-01] Streams border-band Parquet deltas per Z-Order window with origin_h3 pushdown and symmetric [-d_max, +d_max] clamp."""
    if int(win_size) < 1:
        logger.error(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid border_window_size={win_size} (must be >= 1).")
        raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid border_window_size={win_size} (must be >= 1).")
    chunk_len = max(0, end_idx - start_idx + 1)
    has_s, has_m = bool(meta["has_border_single"]), bool(meta["has_border_multi"])
    d_max, c_mins = float(meta["delta_max_s"]), list(meta["c_mins"])
    if d_max <= 0.0 or chunk_len == 0 or num_slugs == 0 or not c_mins or not (has_s or has_m):
        return {}
    single_path, multi_path = meta["single_path"], meta["multi_path"]
    s_min_o, s_max_o = int(meta["single_min_o"]), int(meta["single_max_o"])
    m_min_o, m_max_o = int(meta["multi_min_o"]), int(meta["multi_max_o"])
    v_eff, ow_delta, r_res = float(meta["v_eff_mps"]), float(meta["ow_delta"]), float(meta["r_res_m"])
    tier_deltas: Dict[int, np.ndarray] = {c_min: np.zeros((chunk_len, num_slugs), dtype=np.int32) for c_min in c_mins}
    sc_sql = f"(CASE WHEN dp_n > {r_res} AND dp_n <= {1.5 * r_res} THEN {r_res} / dp_n WHEN dp_n > {1.5 * r_res} THEN 0.0 ELSE 1.0 END)"
    ow_sql = f"CASE WHEN w.is_oneway THEN {ow_delta} * w.dn_e / {v_eff} ELSE 0.0 END" if ow_delta > 0.0 else "0.0"
    raw_dt_s = f"(-((w.dx_e * b.ux + w.dy_e * b.uy) / {v_eff}) + ({ow_sql}))"
    t_corr_s = f"GREATEST(0.0, b.t_hat_s + LEAST({d_max}, GREATEST(-{d_max}, {raw_dt_s})))"
    raw_dt_m = f"(-((w.dx_e * bm.ux + w.dy_e * bm.uy) / {v_eff}) + ({ow_sql}))"
    t_corr_m = f"GREATEST(0.0, bm.t_hat_s + LEAST({d_max}, GREATEST(-{d_max}, {raw_dt_m})))"
    e_keep = " OR ".join(f"(e.t_hat_s > {c * 60.0 - d_max} AND e.t_hat_s <= {c * 60.0 + d_max} AND e.t_corr_s <= {c * 60.0})" for c in c_mins)
    m_keep = " OR ".join(f"(min_t_hat_s > {c * 60.0 - d_max} AND min_t_hat_s <= {c * 60.0 + d_max} AND min_t_corr <= {c * 60.0})" for c in c_mins)
    s_proj = f"COALESCE(SUM(t.cnt_weight), 0)::INTEGER AS c_{c_mins[0]}" if len(c_mins) == 1 else ", ".join(f"COALESCE(SUM(t.cnt_weight) FILTER (WHERE e.t_hat_s > {c * 60.0 - d_max} AND e.t_hat_s <= {c * 60.0 + d_max} AND e.t_corr_s <= {c * 60.0}), 0)::INTEGER AS c_{c}" for c in c_mins)
    m_proj = f"COALESCE(SUM(entity_weight), 0)::INTEGER AS c_{c_mins[0]}" if len(c_mins) == 1 else ", ".join(f"COALESCE(SUM(entity_weight) FILTER (WHERE min_t_hat_s > {c * 60.0 - d_max} AND min_t_hat_s <= {c * 60.0 + d_max} AND min_t_corr <= {c * 60.0}), 0)::INTEGER AS c_{c}" for c in c_mins)
    tgt_s_join = f"JOIN {tgt_single_table} t ON t.target_h3 = e.target_h3" if tgt_single_table else f"JOIN tmp_wide12_tgt_single_agg t ON t.target_res = {t_res} AND t.target_h3 = e.target_h3"
    for w_start in range(start_idx, end_idx + 1, win_size):
        w_end = min(end_idx, w_start + win_size - 1)
        if orig_vec is not None:
            w_slice = orig_vec[w_start - start_idx : w_end - start_idx + 1]
            pos = w_slice[w_slice > 0]
            if len(pos) == 0:
                continue
            o_lo, o_hi = int(pos.min()), int(pos.max())
        else:
            b_row = conn.execute(
                f"SELECT MIN(h3_res{o_res})::BIGINT, MAX(h3_res{o_res})::BIGINT "
                f"FROM tmp_wide12_spine WHERE r12_idx BETWEEN {w_start} AND {w_end} AND h3_res{o_res} > 0"
            ).fetchone()
            if not b_row or b_row[0] is None or b_row[1] is None:
                continue
            o_lo, o_hi = int(b_row[0]), int(b_row[1])
        run_s = has_s and single_path is not None and o_hi >= s_min_o and o_lo <= s_max_o
        run_m = has_m and multi_path is not None and o_hi >= m_min_o and o_lo <= m_max_o
        if not (run_s or run_m):
            continue
        if precomputed_win_table is not None:
            win_cte = ""
            win_src = precomputed_win_table if (w_start == start_idx and w_end == end_idx) else f"(SELECT * FROM {precomputed_win_table} WHERE r12_idx BETWEEN {w_start} AND {w_end})"
        else:
            win_cte = (
                f"WITH win_s AS (SELECT s.r12_idx, s.h3_res{o_res} AS origin_h3, s.is_oneway, "
                f"(s.x_3035 - oc.cx) AS dpx, (s.y_3035 - oc.cy) AS dpy, SQRT(POW(s.x_3035 - oc.cx, 2) + POW(s.y_3035 - oc.cy, 2)) AS dp_n "
                f"FROM tmp_wide12_spine s JOIN tmp_wide12_cell_coords oc ON s.h3_res{o_res} = oc.h3_cell WHERE s.r12_idx BETWEEN {w_start} AND {w_end}), "
                f"win_sc AS (SELECT r12_idx, origin_h3, is_oneway, dpx * {sc_sql} AS dx_e, dpy * {sc_sql} AS dy_e, dp_n * {sc_sql} AS dn_e FROM win_s) "
            )
            win_src = "win_sc"
        if run_s:
            res_s = conn.execute(
                f"{win_cte}SELECT (e.r12_idx - {start_idx})::INTEGER AS r12_idx, t.slug_idx::INTEGER AS slug_idx, {s_proj} "
                f"FROM (SELECT w.r12_idx, b.target_h3, b.t_hat_s, {t_corr_s} AS t_corr_s "
                f"FROM {win_src} w JOIN read_parquet('{Path(single_path).as_posix()}') b "
                f"ON b.origin_h3 = w.origin_h3 WHERE b.origin_h3 BETWEEN {o_lo} AND {o_hi}) e "
                f"{tgt_s_join} WHERE ({e_keep}) GROUP BY 1, 2"
            ).fetchnumpy()
            if len(res_s["r12_idx"]) > 0:
                r_i, s_i = res_s["r12_idx"], res_s["slug_idx"]
                for c_min in c_mins:
                    tier_deltas[c_min][r_i, s_i] += res_s[f"c_{c_min}"]
        if run_m:
            res_m = conn.execute(
                f"{win_cte}SELECT (r12_idx - {start_idx})::INTEGER AS r12_idx, slug_idx::INTEGER AS slug_idx, {m_proj} "
                f"FROM (SELECT w.r12_idx, bm.slug_idx, bm.entity_idx, MAX(bm.entity_weight)::INTEGER AS entity_weight, "
                f"MAX(bm.min_t_hat_s)::DOUBLE AS min_t_hat_s, MIN({t_corr_m})::DOUBLE AS min_t_corr "
                f"FROM {win_src} w JOIN read_parquet('{Path(multi_path).as_posix()}') bm "
                f"ON bm.origin_h3 = w.origin_h3 WHERE bm.origin_h3 BETWEEN {o_lo} AND {o_hi} GROUP BY 1, 2, 3) sub WHERE ({m_keep}) GROUP BY 1, 2"
            ).fetchnumpy()
            if len(res_m["r12_idx"]) > 0:
                r_i, s_i = res_m["r12_idx"], res_m["slug_idx"]
                for c_min in c_mins:
                    tier_deltas[c_min][r_i, s_i] += res_m[f"c_{c_min}"]
    return tier_deltas
