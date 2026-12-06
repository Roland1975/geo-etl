# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import numpy as np
import pyarrow as pa

from core.utils.utils_execution import (
    list_h3_res6_partitions,
    resolve_isochrones_res9_mask_info,
    resolve_valhalla_v3_cache_paths,
)

logger = logging.getLogger(__name__)
_WIDE12_ISO_SQL = Path("core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql")
_MODE_COL_KEY = {"pedestrian": "walk_contours_min_m", "bicycle": "bike_contours_min_m", "transit": "tc_contours_min_m", "auto": "auto_contours_min_m"}
_H3_CIRCUMRADIUS_M: Dict[int, float] = {10: 65.9, 9: 174.4, 8: 461.4, 7: 1220.6}
_MODE_CIRCUITY: Dict[str, float] = {"pedestrian": 1.0, "bicycle": 1.25, "transit": 1.0, "auto": 1.30}


class WideRes12RadialOffsetMixin:
    """
    [REG-WIDE-01], [REG-VAL-12], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-51] Multi-resolution Valhalla v3 pyramid (Res 10/9/8/7),
    continuous bracket interpolation, and O(1) RAM windowed signed radial offset (-Delta_p . u_hat / v_eff).
    """

    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    metric_crs: str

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
        """1. Assigns contours to finest pyramid tiers, computes certain cores, and populates border-band tables."""
        tier_map: Dict[Tuple[str, int], Tuple[int, int]] = pyramid_ctx["tier_map"]
        mode_tiers: Dict[str, List[Tuple[int, int, List[int]]]] = pyramid_ctx["mode_tiers"]
        u_by_res: Dict[int, np.ndarray] = {
            res: self.conn.execute(f"SELECT DISTINCT h3_res{res}::BIGINT AS c FROM tmp_wide12_spine ORDER BY 1 ASC").fetchnumpy()["c"]
            for res in (10, 9, 8, 7)
        }
        walk_mps = float(self.config["backprop_tt_edges_res12.offset_walk_speed_mps"])
        bike_mps = float(self.config["backprop_tt_edges_res12.offset_bike_speed_mps"])
        auto_mps = float(self.config["backprop_tt_edges_res12.offset_auto_speed_mps"])
        ow_factor = float(self.config["backprop_tt_edges_res12.oneway_detour_factor"])
        v_eff_map: Dict[str, float] = {
            "pedestrian": walk_mps / _MODE_CIRCUITY["pedestrian"], "bicycle": bike_mps / _MODE_CIRCUITY["bicycle"],
            "transit": walk_mps / _MODE_CIRCUITY["transit"], "auto": auto_mps / _MODE_CIRCUITY["auto"],
        }
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_wide12_border_edges (tier_idx SMALLINT, origin_h3 BIGINT, target_h3 BIGINT, t_hat_s DOUBLE, ux DOUBLE, uy DOUBLE); "
            "CREATE OR REPLACE TEMP TABLE tmp_wide12_border_multi_ent (tier_idx SMALLINT, origin_h3 BIGINT, slug_idx SMALLINT, entity_idx INTEGER, entity_weight INTEGER, min_t_hat_s DOUBLE, t_hat_s DOUBLE, ux DOUBLE, uy DOUBLE);"
        )
        iso_tpl = _WIDE12_ISO_SQL.read_text(encoding="utf-8")
        iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, int]] = {}
        uncov_by_tier: Dict[Tuple[str, int], np.ndarray] = {}
        border_tier_meta: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
        tier_counter = 0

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
                delta_max = (r_res_m / v_eff) * (ow_factor if m_name == "auto" else 1.0)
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
                q_iso = self.render_sql(
                    iso_tpl, iso_res9_expr=iso_expr, iso_target_col="i.target_h3", iso_target_res_filter=f"AND i.target_res = {t_res}",
                    m_name=m_name, origin_res=o_res, target_res=t_res, max_c_min=max_fetch_c, r_res_m=r_res_m,
                    prev_c_case_sql=prev_c_sql, single_cnt_proj=single_proj, multi_cnt_proj=multi_proj, sum_cnt_proj=sum_proj,
                )
                iso_res = self.conn.execute(q_iso).fetchnumpy()
                o_idx_arr, s_idx_arr = iso_res["o_idx"], iso_res["slug_idx"]
                for c_min in c_mins:
                    mat = np.zeros((num_orig, num_slugs), dtype=np.int32)
                    if len(o_idx_arr) > 0:
                        mat[o_idx_arr, s_idx_arr] = iso_res[f"c_{c_min}"]
                    iso_mats[(m_name, c_min)] = (mat, o_res)

                band_e = " OR ".join(f"(e.t_hat_s > {c * 60.0 - delta_max} AND e.t_hat_s <= {c * 60.0 + delta_max})" for c in c_mins)
                band_m = " OR ".join(f"(MIN(e.t_hat_s) > {c * 60.0 - delta_max} AND MIN(e.t_hat_s) <= {c * 60.0 + delta_max})" for c in c_mins)
                self.conn.execute(
                    f"INSERT INTO tmp_wide12_border_edges SELECT {tier_counter}::SMALLINT, e.origin_h3, e.target_h3, e.t_hat_s, e.ux, e.uy "
                    f"FROM tmp_wide12_tier_edges e SEMI JOIN tmp_wide12_tgt_single_agg t ON t.target_res = {t_res} AND t.target_h3 = e.target_h3 "
                    f"WHERE e.origin_h3 > 0 AND ({band_e})"
                )
                self.conn.execute(
                    f"INSERT INTO tmp_wide12_border_multi_ent WITH m_min AS ("
                    f"SELECT e.origin_h3, m.slug_idx, m.entity_idx, MAX(m.entity_weight)::INTEGER AS entity_weight, MIN(e.t_hat_s)::DOUBLE AS min_t_hat_s "
                    f"FROM tmp_wide12_tier_edges e JOIN tmp_wide12_tgt_multi_ent m ON m.target_res = {t_res} AND e.target_h3 = m.target_h3 "
                    f"WHERE e.origin_h3 > 0 GROUP BY 1, 2, 3 HAVING ({band_m})) "
                    f"SELECT {tier_counter}::SMALLINT, mm.origin_h3, mm.slug_idx, mm.entity_idx, mm.entity_weight, mm.min_t_hat_s, e.t_hat_s, e.ux, e.uy "
                    f"FROM m_min mm JOIN tmp_wide12_tgt_multi_ent m ON m.target_res = {t_res} AND m.slug_idx = mm.slug_idx AND m.entity_idx = mm.entity_idx "
                    f"JOIN tmp_wide12_tier_edges e ON e.origin_h3 = mm.origin_h3 AND e.target_h3 = m.target_h3 WHERE ({band_e})"
                )
                c_s = self.conn.execute(f"SELECT EXISTS (SELECT 1 FROM tmp_wide12_border_edges WHERE tier_idx = {tier_counter})").fetchone()
                c_m = self.conn.execute(f"SELECT EXISTS (SELECT 1 FROM tmp_wide12_border_multi_ent WHERE tier_idx = {tier_counter})").fetchone()
                border_tier_meta[(m_name, o_res, t_res)] = {
                    "tier_idx": tier_counter, "c_mins": list(c_mins), "v_eff_mps": v_eff, "ow_delta": ow_delta,
                    "r_res_m": r_res_m, "delta_max_s": delta_max, "has_border_single": bool(c_s and c_s[0]), "has_border_multi": bool(c_m and c_m[0]),
                }
                tier_counter += 1

        self.conn.execute("DROP TABLE IF EXISTS tmp_wide12_tier_edges;")
        return iso_mats, u_by_res, uncov_by_tier, border_tier_meta

    def _apply_radial_offset_window_deltas(
        self: Any, start_idx: int, end_idx: int, num_slugs: int,
        border_tier_meta: Dict[Tuple[str, int, int], Dict[str, Any]],
    ) -> Dict[Tuple[str, int], np.ndarray]:
        """1. Evaluates signed radial offset border deltas in O(1) RAM Z-Order windows across active tiers."""
        chunk_len = max(0, end_idx - start_idx + 1)
        deltas: Dict[Tuple[str, int], np.ndarray] = {}
        if chunk_len == 0 or num_slugs == 0 or not border_tier_meta:
            return deltas
        win_size = int(self.config["build_wide_feature_table_res12.z_order_window_size"])

        for (m_name, o_res, t_res), meta in border_tier_meta.items():
            has_s, has_m = bool(meta["has_border_single"]), bool(meta["has_border_multi"])
            if not (has_s or has_m):
                continue
            tier_idx, c_mins = int(meta["tier_idx"]), list(meta["c_mins"])
            v_eff, ow_delta, r_res, d_max = float(meta["v_eff_mps"]), float(meta["ow_delta"]), float(meta["r_res_m"]), float(meta["delta_max_s"])
            for c_min in c_mins:
                deltas[(m_name, c_min)] = np.zeros((chunk_len, num_slugs), dtype=np.int32)
            sc_sql = f"(CASE WHEN dp_n > {r_res} AND dp_n <= {1.5 * r_res} THEN {r_res} / dp_n WHEN dp_n > {1.5 * r_res} THEN 0.0 ELSE 1.0 END)"
            ow_sql = f"CASE WHEN w.is_oneway THEN {ow_delta} * w.dn_e / {v_eff} ELSE 0.0 END" if ow_delta > 0.0 else "0.0"
            s_proj = ", ".join(f"COALESCE(SUM(t.cnt_weight) FILTER (WHERE e.t_hat_s > {c * 60.0 - d_max} AND e.t_hat_s <= {c * 60.0 + d_max} AND e.t_corr_s <= {c * 60.0}), 0)::INTEGER AS c_{c}" for c in c_mins)
            m_proj = ", ".join(f"COALESCE(SUM(entity_weight) FILTER (WHERE min_t_hat_s > {c * 60.0 - d_max} AND min_t_hat_s <= {c * 60.0 + d_max} AND min_t_corr <= {c * 60.0}), 0)::INTEGER AS c_{c}" for c in c_mins)
            for w_start in range(start_idx, end_idx + 1, win_size):
                w_end = min(end_idx, w_start + win_size - 1)
                win_cte = (
                    f"WITH win_s AS (SELECT s.r12_idx, s.h3_res{o_res} AS origin_h3, s.is_oneway, "
                    f"(s.x_3035 - oc.cx) AS dpx, (s.y_3035 - oc.cy) AS dpy, SQRT(POW(s.x_3035 - oc.cx, 2) + POW(s.y_3035 - oc.cy, 2)) AS dp_n "
                    f"FROM tmp_wide12_spine s JOIN tmp_wide12_cell_coords oc ON s.h3_res{o_res} = oc.h3_cell WHERE s.r12_idx BETWEEN {w_start} AND {w_end}), "
                    f"win_sc AS (SELECT r12_idx, origin_h3, is_oneway, dpx * {sc_sql} AS dx_e, dpy * {sc_sql} AS dy_e, dp_n * {sc_sql} AS dn_e FROM win_s) "
                )
                if has_s:
                    res_s = self.conn.execute(
                        f"{win_cte}SELECT (e.r12_idx - {start_idx})::INTEGER AS r12_idx, t.slug_idx::INTEGER AS slug_idx, {s_proj} "
                        f"FROM (SELECT w.r12_idx, b.target_h3, b.t_hat_s, GREATEST(0.0, b.t_hat_s - ((w.dx_e * b.ux + w.dy_e * b.uy) / {v_eff}) + ({ow_sql})) AS t_corr_s "
                        f"FROM win_sc w JOIN tmp_wide12_border_edges b ON b.tier_idx = {tier_idx} AND b.origin_h3 = w.origin_h3) e "
                        f"JOIN tmp_wide12_tgt_single_agg t ON t.target_res = {t_res} AND t.target_h3 = e.target_h3 GROUP BY 1, 2"
                    ).fetchnumpy()
                    if len(res_s["r12_idx"]) > 0:
                        r_i, s_i = res_s["r12_idx"], res_s["slug_idx"]
                        for c_min in c_mins:
                            deltas[(m_name, c_min)][r_i, s_i] += res_s[f"c_{c_min}"]
                if has_m:
                    res_m = self.conn.execute(
                        f"{win_cte}SELECT (r12_idx - {start_idx})::INTEGER AS r12_idx, slug_idx::INTEGER AS slug_idx, {m_proj} "
                        f"FROM (SELECT w.r12_idx, bm.slug_idx, bm.entity_idx, MAX(bm.entity_weight)::INTEGER AS entity_weight, MAX(bm.min_t_hat_s)::DOUBLE AS min_t_hat_s, "
                        f"MIN(GREATEST(0.0, bm.t_hat_s - ((w.dx_e * bm.ux + w.dy_e * bm.uy) / {v_eff}) + ({ow_sql})))::DOUBLE AS min_t_corr "
                        f"FROM win_sc w JOIN tmp_wide12_border_multi_ent bm ON bm.tier_idx = {tier_idx} AND bm.origin_h3 = w.origin_h3 GROUP BY 1, 2, 3) sub GROUP BY 1, 2"
                    ).fetchnumpy()
                    if len(res_m["r12_idx"]) > 0:
                        r_i, s_i = res_m["r12_idx"], res_m["slug_idx"]
                        for c_min in c_mins:
                            deltas[(m_name, c_min)][r_i, s_i] += res_m[f"c_{c_min}"]
        return deltas

    @staticmethod
    def _compute_continuous_bracket_time_scalar(
        prev_c_min: int, min_c_min: int, r_m: float, r_prev_m: float, r_curr_m: float,
        dx_tgt: float, dy_tgt: float, dpx: float, dpy: float,
        mode: str, origin_res: int, v_eff_mps: float,
        is_oneway: bool = False, oneway_detour_factor: float = 1.35,
    ) -> float:
        """1. Pure analytical formula matching SQL bracket interpolation + signed radial projection + auto-only oneway detour."""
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
        return max(0.0, t_hat_s + proj_dt + ow_dt)
