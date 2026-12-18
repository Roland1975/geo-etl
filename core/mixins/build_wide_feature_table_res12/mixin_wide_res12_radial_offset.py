# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import numpy as np
import pyarrow as pa

from core.utils.utils_execution import (
    compute_effective_radial_delta_max,
    export_tier_border_parquets,
    finalize_tier_border_parquets,
    list_h3_res6_partitions,
    query_tier_border_window_deltas,
    resolve_isochrones_res9_mask_info,
    resolve_valhalla_v3_cache_paths,
)

logger = logging.getLogger(__name__)
_WIDE12_ISO_SQL = Path("core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql")
_MODE_COL_KEY = {"pedestrian": "walk_contours_min_m", "bicycle": "bike_contours_min_m", "transit": "tc_contours_min_m", "auto": "auto_contours_min_m"}
_H3_CIRCUMRADIUS_M: Dict[int, float] = {10: 65.9, 9: 174.4, 8: 461.4, 7: 1220.6}
_MODE_CIRCUITY: Dict[str, float] = {"pedestrian": 1.0, "bicycle": 1.25, "transit": 1.0, "auto": 1.30}
_TIER_BATCH_RES_DIV: Dict[int, int] = {10: 1, 9: 1, 8: 6, 7: 10}


class WideRes12RadialOffsetMixin:
    """
    [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-51] Multi-resolution Valhalla v3 pyramid (Res 10/9/8/7),
    continuous bracket interpolation, and O(1) RAM windowed signed radial offset (-Delta_p . u_hat / v_eff).
    """

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str
    borders_dir: Optional[Path]
    _persist_borders_dir: Optional[Path]

    def _resolve_pyramid_tiers_and_coords(
        self: Any, iso_modes: Tuple[str, ...]
    ) -> Tuple[Optional[str], Dict[str, Any], bool]:
        """1. Detects h3_res6_v3 pyramid partitions (primary) vs legacy_v2 and materializes scalar EPSG:3035 coords."""
        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        has_v3 = bool(
            list_h3_res6_partitions(Path(v3_paths["shared_isochrones_dir"]))
            or list_h3_res6_partitions(Path(v3_paths["transit_isochrones_dir"]))
        )
        if has_v3:
            iso_expr, tier_map = resolve_isochrones_res9_mask_info(
                self.conn, self.config, iso_modes, "tmp_wide12_spine", "h3_res9", "h3_res8",
                scope="v3", return_tier_map=True, res_cols={10: "h3_res10", 9: "h3_res9", 8: "h3_res8", 7: "h3_res7"},
            )
            if iso_expr is None or not tier_map:
                return None, {}, False
            grouped: Dict[Tuple[str, int, int], Set[int]] = {}
            for (m_name, c_min), (o_res, t_res) in tier_map.items():
                grouped.setdefault((str(m_name), int(o_res), int(t_res)), set()).add(int(c_min))
            mode_tiers: Dict[str, List[Tuple[int, int, List[int]]]] = {}
            for (m_name, o_res, t_res), c_set in sorted(grouped.items(), key=lambda kv: (kv[0][0], -kv[0][1], -kv[0][2])):
                mode_tiers.setdefault(m_name, []).append((o_res, t_res, sorted(c_set)))
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_wide12_cell_coords AS WITH all_cells AS ("
                "SELECT DISTINCT h3_res10::BIGINT AS c FROM tmp_wide12_spine WHERE h3_res10 > 0 "
                "UNION SELECT DISTINCT h3_res9::BIGINT FROM tmp_wide12_spine WHERE h3_res9 > 0 "
                "UNION SELECT DISTINCT h3_res8::BIGINT FROM tmp_wide12_spine WHERE h3_res8 > 0 "
                "UNION SELECT DISTINCT h3_res7::BIGINT FROM tmp_wide12_spine WHERE h3_res7 > 0 "
                "UNION SELECT DISTINCT target_h3::BIGINT FROM tmp_wide12_tgt_single_agg WHERE target_h3 > 0 "
                "UNION SELECT DISTINCT target_h3::BIGINT FROM tmp_wide12_tgt_multi_ent WHERE target_h3 > 0), "
                "pts AS (SELECT c AS h3_cell, ST_Transform(ST_Point(h3_cell_to_lng_udf(c), h3_cell_to_lat_udf(c)), "
                f"'OGC:CRS84', '{self.metric_crs}', true) AS pt FROM all_cells) "
                "SELECT h3_cell::BIGINT AS h3_cell, ST_X(pt)::DOUBLE AS cx, ST_Y(pt)::DOUBLE AS cy FROM pts"
            )
            return iso_expr, {"tier_map": tier_map, "mode_tiers": mode_tiers}, True

        iso_expr, mode_res_map = resolve_isochrones_res9_mask_info(
            self.conn, self.config, iso_modes, "tmp_wide12_spine", "h3_res9", "h3_res8"
        )
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_wide12_cell_coords AS SELECT 0::BIGINT AS h3_cell, 0.0::DOUBLE AS cx, 0.0::DOUBLE AS cy WHERE 1=0")
        return iso_expr, {"mode_res_map": mode_res_map}, False

    def _prepare_tier_core_and_borders(
        self: Any, iso_expr: str, pyramid_ctx: Dict[str, Any], num_slugs: int,
        slug_meta_list: List[Dict[str, Any]], active_modes: List[str],
    ) -> Tuple[
        Dict[Tuple[str, int], Tuple[np.ndarray, int]],
        Dict[int, np.ndarray],
        Dict[Tuple[str, int], np.ndarray],
        Dict[Tuple[str, int, int], Dict[str, Any]],
    ]:
        """1. Assigns contours to finest pyramid tiers, computes certain cores, and streams sorted ZSTD border Parquets."""
        tier_map: Dict[Tuple[str, int], Tuple[int, int]] = pyramid_ctx["tier_map"]
        mode_tiers: Dict[str, List[Tuple[int, int, List[int]]]] = pyramid_ctx["mode_tiers"]
        u_by_res: Dict[int, np.ndarray] = {
            res: self.conn.execute(f"SELECT DISTINCT h3_res{res}::BIGINT AS c FROM tmp_wide12_spine ORDER BY 1 ASC").fetchnumpy()["c"]
            for res in (10, 9, 8, 7)
        }
        walk_mps, bike_mps, auto_mps = float(self.config["backprop_tt_edges_res12.offset_walk_speed_mps"]), float(self.config["backprop_tt_edges_res12.offset_bike_speed_mps"]), float(self.config["backprop_tt_edges_res12.offset_auto_speed_mps"])
        ow_factor, min_o_res, max_d_sec = float(self.config["backprop_tt_edges_res12.oneway_detour_factor"]), int(self.config["build_wide_feature_table_res12.radial_offset_min_origin_res"]), float(self.config["build_wide_feature_table_res12.radial_offset_max_delta_sec"])
        tier_batch_size, rg_size = int(self.config["build_wide_feature_table_res12.tier_origin_batch_size"]), int(self.config["global.parquet_row_group_size"])
        if tier_batch_size < 1:
            logger.error(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid tier_origin_batch_size={tier_batch_size} (must be >= 1).")
            raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid tier_origin_batch_size={tier_batch_size} (must be >= 1).")
        v_eff_map: Dict[str, float] = {
            "pedestrian": walk_mps / _MODE_CIRCUITY["pedestrian"], "bicycle": bike_mps / _MODE_CIRCUITY["bicycle"],
            "transit": walk_mps / _MODE_CIRCUITY["transit"], "auto": auto_mps / _MODE_CIRCUITY["auto"],
        }
        if self._persist_borders_dir is not None:
            borders_dir = self._persist_borders_dir; borders_dir.mkdir(parents=True, exist_ok=True)
        else:
            _, borders_dir = self.create_temp_workspace("wide12_borders")
        self.borders_dir, iso_tpl = borders_dir, _WIDE12_ISO_SQL.read_text(encoding="utf-8")
        iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, int]] = {}; uncov_by_tier: Dict[Tuple[str, int], np.ndarray] = {}
        border_tier_meta: Dict[Tuple[str, int, int], Dict[str, Any]] = {}; tier_counter = 0

        for m_name in active_modes:
            if m_name not in mode_tiers:
                continue
            col_key = _MODE_COL_KEY[m_name]
            req_c_mins = sorted({c_min for meta in slug_meta_list if meta["emit_individual_iso_cols"] for c_min, _ in self._parse_contour_pairs(meta[col_key])})
            if not req_c_mins:
                continue
            tiers_list = mode_tiers[m_name]
            tier_grid: Dict[Tuple[int, int], List[int]] = {(o_r, t_r): gc for o_r, t_r, gc in tiers_list}
            tier_req: Dict[Tuple[int, int], List[int]] = {}
            for c_min in req_c_mins:
                if (m_name, c_min) in tier_map:
                    t_key = tier_map[(m_name, c_min)]
                else:
                    chosen = next(((o_r, t_r) for o_r, t_r, gc in tiers_list if gc and max(gc) >= c_min), None)
                    t_key = chosen if chosen is not None else (tiers_list[-1][0], tiers_list[-1][1])
                tier_req.setdefault(t_key, []).append(c_min)

            v_eff = v_eff_map[m_name]
            ow_delta = max(0.0, ow_factor - 1.0) if m_name == "auto" else 0.0
            for (o_res, t_res), c_mins in tier_req.items():
                grid_c, r_res_m = tier_grid[(o_res, t_res)], _H3_CIRCUMRADIUS_M[o_res]
                delta_max = compute_effective_radial_delta_max(o_res, r_res_m, v_eff, m_name, ow_factor, min_o_res, max_d_sec)
                u_orig = u_by_res[o_res]
                num_orig = len(u_orig)
                orig_tbl = pa.table({"o_idx": pa.array(np.arange(num_orig, dtype=np.int32), type=pa.int32()), "origin_h3": pa.array(u_orig, type=pa.int64())})
                self.conn.register("v_wide12_iso_orig_arr", orig_tbl)
                try:
                    self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_origins AS SELECT * FROM v_wide12_iso_orig_arr")
                finally:
                    self.conn.unregister("v_wide12_iso_orig_arr")
                del orig_tbl

                cov_sub = f"(SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = {o_res} AND target_res = {t_res}) i"
                uncov_sql = (
                    f"SELECT o.o_idx::INTEGER AS o_idx, o.origin_h3::BIGINT AS target_h3 FROM tmp_wide12_iso_origins o ANTI JOIN {cov_sub} ON o.origin_h3 = i.origin_h3 WHERE o.origin_h3 > 0"
                    if o_res == t_res else (
                        f"SELECT DISTINCT o.o_idx::INTEGER AS o_idx, s.h3_res{t_res}::BIGINT AS target_h3 FROM tmp_wide12_iso_origins o JOIN tmp_wide12_spine s ON o.origin_h3 = s.h3_res{o_res} ANTI JOIN {cov_sub} ON o.origin_h3 = i.origin_h3 WHERE s.h3_res{t_res} > 0"
                        if o_res < t_res else
                        f"SELECT o.o_idx::INTEGER AS o_idx, h3_to_parent_macro(o.origin_h3, {t_res})::BIGINT AS target_h3 FROM tmp_wide12_iso_origins o ANTI JOIN {cov_sub} ON o.origin_h3 = i.origin_h3 WHERE o.origin_h3 > 0"
                    )
                )
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_uncovered_origins AS {uncov_sql}")
                uncov_idx = self.conn.execute("SELECT DISTINCT o_idx::INTEGER AS o_idx FROM tmp_wide12_iso_uncovered_origins").fetchnumpy()["o_idx"]
                if len(uncov_idx) > 0:
                    u_mk = np.zeros(num_orig, dtype=bool)
                    u_mk[uncov_idx] = True
                    uncov_by_tier[(m_name, o_res)] = u_mk

                max_fetch_c = next((g for g in grid_c if g * 60.0 >= max(c_mins) * 60.0 + delta_max), grid_c[-1])
                prev_c_sql = ("CASE r.min_c " + " ".join(f"WHEN {grid_c[i]} THEN {grid_c[i - 1]}" for i in range(1, len(grid_c))) + " ELSE 0 END") if len(grid_c) > 1 else "0"
                single_proj = ", ".join(f"COALESCE(SUM(s.cnt_weight) FILTER (WHERE e.t_hat_s <= {c * 60.0 - delta_max}), 0)::INTEGER AS c_{c}" for c in c_mins)
                multi_proj = ", ".join(f"COALESCE(SUM(entity_weight) FILTER (WHERE min_t_hat_s <= {c * 60.0 - delta_max}), 0)::INTEGER AS c_{c}" for c in c_mins)
                sum_proj = ", ".join(f"COALESCE(SUM(c_{c}), 0)::INTEGER AS c_{c}" for c in c_mins)
                eff_batch = max(1, tier_batch_size // _TIER_BATCH_RES_DIV[o_res])
                tier_mats: Dict[int, np.ndarray] = {c_min: np.zeros((num_orig, num_slugs), dtype=np.int32) for c_min in c_mins}
                border_state: Dict[str, Any] = {}
                n_batches = 0
                try:
                    for b_start in range(0, num_orig, eff_batch):
                        b_end = min(num_orig, b_start + eff_batch)
                        o_lo, o_hi = int(u_orig[b_start]), int(u_orig[b_end - 1])
                        q_iso = self.render_sql(
                            iso_tpl, iso_res9_expr=iso_expr, iso_target_col="i.target_h3", iso_target_res_filter=f"AND i.target_res = {t_res}",
                            m_name=m_name, origin_res=o_res, target_res=t_res, max_c_min=max_fetch_c, r_res_m=r_res_m,
                            o_lo=o_lo, o_hi=o_hi, o_idx_lo=b_start, o_idx_hi=b_end - 1,
                            prev_c_case_sql=prev_c_sql, single_cnt_proj=single_proj, multi_cnt_proj=multi_proj, sum_cnt_proj=sum_proj,
                        )
                        try:
                            iso_res = self.conn.execute(q_iso).fetchnumpy()
                            o_idx_arr, s_idx_arr = iso_res["o_idx"], iso_res["slug_idx"]
                            if len(o_idx_arr) > 0:
                                for c_min in c_mins:
                                    tier_mats[c_min][o_idx_arr, s_idx_arr] = iso_res[f"c_{c_min}"]
                            del iso_res
                            if delta_max > 0.0:
                                export_tier_border_parquets(
                                    self.conn, borders_dir, tier_counter, t_res, c_mins, delta_max, rg_size,
                                    stream_state=border_state, tgt_single_table=f"tmp_wide12_tgt_single_r{t_res}",
                                )
                        finally:
                            self.conn.execute("DROP TABLE IF EXISTS tmp_wide12_tier_edges;")
                        n_batches += 1
                finally:
                    b_meta = finalize_tier_border_parquets(border_state)
                for c_min in c_mins:
                    iso_mats[(m_name, c_min)] = (tier_mats[c_min], o_res)
                border_tier_meta[(m_name, o_res, t_res)] = {
                    **b_meta, "tier_idx": tier_counter, "c_mins": list(c_mins), "v_eff_mps": v_eff,
                    "ow_delta": ow_delta, "r_res_m": r_res_m, "delta_max_s": delta_max,
                }
                logger.info(
                    f"[REG-WIDE-01] Tier {m_name} R{o_res}->R{t_res}: origins={num_orig}, "
                    f"eff_batch={eff_batch}, batches={n_batches}, border_s={b_meta['has_border_single']}, border_m={b_meta['has_border_multi']}."
                )
                tier_counter += 1

        return iso_mats, u_by_res, uncov_by_tier, border_tier_meta

    def _apply_radial_offset_window_deltas(
        self: Any, start_idx: int, end_idx: int, num_slugs: int,
        border_tier_meta: Dict[Tuple[str, int, int], Dict[str, Any]],
        orig_vecs_by_res: Optional[Dict[int, np.ndarray]] = None,
    ) -> Dict[Tuple[str, int], np.ndarray]:
        """1. Streams signed radial offset border deltas in O(1) RAM Z-Order windows with per-o_res tmp_wide12_win_sc reuse."""
        chunk_len = max(0, end_idx - start_idx + 1)
        deltas: Dict[Tuple[str, int], np.ndarray] = {}
        if chunk_len == 0 or num_slugs == 0 or not border_tier_meta:
            return deltas
        win_size = int(self.config["build_wide_feature_table_res12.border_window_size"])
        if win_size < 1:
            logger.error(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid border_window_size={win_size} (must be >= 1).")
            raise ValueError(f"[REG-WIDE-01] [GLOBAL-ARC-25] Invalid border_window_size={win_size} (must be >= 1).")
        by_o_res: Dict[int, List[Tuple[str, int, Dict[str, Any]]]] = {}
        for (m_name, o_res, t_res), meta in border_tier_meta.items():
            if float(meta["delta_max_s"]) > 0.0 and meta["c_mins"] and (bool(meta["has_border_single"]) or bool(meta["has_border_multi"])):
                by_o_res.setdefault(int(o_res), []).append((m_name, int(t_res), meta))
        for o_res in sorted(by_o_res.keys(), reverse=True):
            tiers = by_o_res[o_res]
            o_vec = orig_vecs_by_res[o_res] if (orig_vecs_by_res is not None and o_res in orig_vecs_by_res) else None
            if o_vec is not None:
                pos = o_vec[o_vec > 0]
                if len(pos) == 0:
                    continue
                o_lo, o_hi = int(pos.min()), int(pos.max())
                if not any(
                    (bool(m["has_border_single"]) and m["single_path"] is not None and o_hi >= int(m["single_min_o"]) and o_lo <= int(m["single_max_o"]))
                    or (bool(m["has_border_multi"]) and m["multi_path"] is not None and o_hi >= int(m["multi_min_o"]) and o_lo <= int(m["multi_max_o"]))
                    for _, _, m in tiers
                ):
                    continue
            r_res = _H3_CIRCUMRADIUS_M[o_res]
            sc_sql = f"(CASE WHEN dp_n > {r_res} AND dp_n <= {1.5 * r_res} THEN {r_res} / dp_n WHEN dp_n > {1.5 * r_res} THEN 0.0 ELSE 1.0 END)"
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_wide12_win_sc AS WITH win_s AS (SELECT s.r12_idx, s.h3_res{o_res} AS origin_h3, s.is_oneway, "
                f"(s.x_3035 - oc.cx) AS dpx, (s.y_3035 - oc.cy) AS dpy, SQRT(POW(s.x_3035 - oc.cx, 2) + POW(s.y_3035 - oc.cy, 2)) AS dp_n "
                f"FROM tmp_wide12_spine s JOIN tmp_wide12_cell_coords oc ON s.h3_res{o_res} = oc.h3_cell WHERE s.r12_idx BETWEEN {start_idx} AND {end_idx}) "
                f"SELECT r12_idx, origin_h3, is_oneway, dpx * {sc_sql} AS dx_e, dpy * {sc_sql} AS dy_e, dp_n * {sc_sql} AS dn_e FROM win_s"
            )
            try:
                for m_name, t_res, meta in tiers:
                    t_deltas = query_tier_border_window_deltas(self.conn, start_idx, end_idx, win_size, o_res, t_res, meta, num_slugs, orig_vec=o_vec, precomputed_win_table="tmp_wide12_win_sc", tgt_single_table=f"tmp_wide12_tgt_single_r{t_res}")
                    for c_min, d_mat in t_deltas.items():
                        deltas[(m_name, c_min)] = d_mat
            finally:
                self.conn.execute("DROP TABLE IF EXISTS tmp_wide12_win_sc;")
        return deltas

    @staticmethod
    def _compute_continuous_bracket_time_scalar(
        prev_c_min: int, min_c_min: int, r_m: float, r_prev_m: float, r_curr_m: float,
        dx_tgt: float, dy_tgt: float, dpx: float, dpy: float,
        mode: str, origin_res: int, v_eff_mps: float,
        oneway_detour_factor: float, min_origin_res: int, max_delta_sec: Optional[float],
        is_oneway: bool = False,
    ) -> float:
        """1. Pure analytical formula matching SQL bracket interpolation + bounded symmetric radial projection + auto-only oneway detour."""
        r_res = _H3_CIRCUMRADIUS_M[origin_res]
        if min_c_min <= 0 or (r_m < r_res and prev_c_min == 0):
            return -1000000.0
        eps_lam = 0.0 if prev_c_min == 0 else 0.01
        lam = min(1.0, max(eps_lam, (r_m - r_prev_m) / max(1.0, r_curr_m - r_prev_m)))
        t_hat_s = prev_c_min * 60.0 + lam * (min_c_min - prev_c_min) * 60.0
        ux, uy = (0.0, 0.0) if r_m < r_res else (dx_tgt / r_m, dy_tgt / r_m)
        dp_n = math.hypot(dpx, dpy)
        sc = 0.0 if dp_n > 1.5 * r_res else (r_res / dp_n if dp_n > r_res else 1.0)
        dx_e, dy_e, dn_e = dpx * sc, dpy * sc, dp_n * sc
        proj_dt = -((dx_e * ux + dy_e * uy) / v_eff_mps)
        ow_dt = (max(0.0, oneway_detour_factor - 1.0) * dn_e / v_eff_mps) if (mode == "auto" and is_oneway) else 0.0
        if max_delta_sec is not None:
            eff_d_max = compute_effective_radial_delta_max(origin_res, r_res, v_eff_mps, mode, oneway_detour_factor, min_origin_res, max_delta_sec)
            dt = 0.0 if eff_d_max <= 0.0 else min(eff_d_max, max(-eff_d_max, proj_dt + ow_dt))
        else:
            dt = 0.0 if origin_res < min_origin_res else (proj_dt + ow_dt)
        return max(0.0, t_hat_s + dt)
