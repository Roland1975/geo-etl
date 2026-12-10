# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.utils_execution import load_valhalla_routing_profiles_csv

logger = logging.getLogger(__name__)
_WIDE12_WIN_SQL = Path("core/sql/build_wide_feature_table_res12/03_window_reachability.sql")
_WIDE12_ISO_SQL = Path("core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql")
_MODE_COL_KEY = {"pedestrian": "walk_contours_min_m", "bicycle": "bike_contours_min_m", "transit": "tc_contours_min_m", "auto": "auto_contours_min_m"}
_SPINE_CHUNK_ROWS = 500_000


class WideRes12MatrixMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Assembles vectorized PyArrow boolean
    and integer count columns across 4 modes (pedestrian, bicycle, transit, auto) via disjoint Z-Order streaming chunks.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _parse_contour_pairs(raw_spec: str) -> List[Tuple[int, int]]:
        """1. Parses pipe-separated '<duration_min>:<max_dist_m>' tokens into sorted (c_min, c_dist_m) tuples."""
        clean = (raw_spec or "").strip()
        if not clean or clean.upper() == "NONE":
            return []
        pairs: List[Tuple[int, int]] = []
        for token in clean.split("|"):
            tok = token.strip()
            if ":" in tok:
                p_min, p_dist = tok.split(":", 1)
                c_min, c_dist = int(float(p_min.strip())), int(float(p_dist.strip()))
                if c_min > 0 and c_dist > 0:
                    pairs.append((c_min, c_dist))
        pairs.sort(key=lambda item: (item[0], item[1]))
        return pairs

    def _compute_mode_profile_matrices(
        self: Any, tt_edges_expr: str, h3_r12_vec: np.ndarray, start_idx: int, end_idx: int,
        num_slugs: int, slug_meta_list: List[Dict[str, Any]], active_modes: List[str],
        uncov_masks: Optional[Dict[str, np.ndarray]] = None,
    ) -> Dict[Tuple[str, int, int], np.ndarray]:
        """
        1. Collects all distinct (c_min, c_dist_m) contour pairs per active mode across qualifying tuples.
        2. Evaluates all contours in a single pass per mode and Z-Order window on slice [start_idx, end_idx].
        """
        chunk_len = max(0, end_idx - start_idx + 1)
        mode_pairs: Dict[str, List[Tuple[int, int]]] = {}
        for m_name in active_modes:
            col_key = _MODE_COL_KEY[m_name]
            pair_set: Set[Tuple[int, int]] = set()
            for meta in slug_meta_list:
                if meta["emit_individual_iso_cols"]:
                    pair_set.update(self._parse_contour_pairs(meta[col_key]))
            if pair_set:
                mode_pairs[m_name] = sorted(pair_set)

        prof_mats: Dict[Tuple[str, int, int], np.ndarray] = {
            (m_name, c_min, c_dist): np.zeros((chunk_len, num_slugs), dtype=np.int32)
            for m_name, p_list in mode_pairs.items()
            for (c_min, c_dist) in p_list
        }
        window_size = int(self.config["build_wide_feature_table_res12.z_order_window_size"])
        win_tpl = _WIDE12_WIN_SQL.read_text(encoding="utf-8")

        for m_name, p_list in mode_pairs.items():
            max_sec = max(c_min * 60 for c_min, _ in p_list)
            max_dist_m = max(c_dist for _, c_dist in p_list)
            cnt_proj = ", ".join(
                f"COALESCE(SUM(entity_weight) FILTER (WHERE min_tt <= {c_min * 60} AND min_dist <= {c_dist}), 0)::INTEGER AS c_{c_min}_{c_dist}"
                for c_min, c_dist in p_list
            )
            mode_uncov = uncov_masks[m_name] if (uncov_masks and m_name in uncov_masks) else None
            for w_start in range(start_idx, end_idx + 1, window_size):
                w_end = min(end_idx, w_start + window_size - 1)
                eff_start, eff_end = w_start, w_end
                if mode_uncov is not None:
                    w_nz = np.flatnonzero(mode_uncov[w_start - start_idx : w_end - start_idx + 1])
                    if len(w_nz) == 0:
                        continue
                    eff_start, eff_end = w_start + int(w_nz[0]), w_start + int(w_nz[-1])
                r12_lo, r12_hi = int(h3_r12_vec[eff_start - start_idx]), int(h3_r12_vec[eff_end - start_idx])
                q_win = self.render_sql(
                    win_tpl, tt_edges_expr=tt_edges_expr, start_idx=eff_start, end_idx=eff_end,
                    r12_lo=r12_lo, r12_hi=r12_hi, m_name=m_name, max_sec=max_sec,
                    max_dist_m=max_dist_m, cnt_proj=cnt_proj,
                )
                win_res = self.conn.execute(q_win).fetchnumpy()
                if len(win_res["r12_idx"]) > 0:
                    r_idx, s_idx = win_res["r12_idx"] - start_idx, win_res["slug_idx"]
                    for c_min, c_dist in p_list:
                        prof_mats[(m_name, c_min, c_dist)][r_idx, s_idx] = win_res[f"c_{c_min}_{c_dist}"]
        return prof_mats

    def _compute_res9_isochrone_matrices(
        self: Any, iso_expr: str, mode_res_map: Dict[str, int], num_slugs: int, slug_meta_list: List[Dict[str, Any]],
    ) -> Tuple[Dict[Tuple[str, int], Tuple[np.ndarray, int]], np.ndarray, np.ndarray, Dict[str, Tuple[np.ndarray, int]]]:
        """1. Aggregates K=inf Res 9 isochrone reachability at origin_h3 grain and tracks uncovered origins [REG-VAL-12]."""
        iso_tpl = _WIDE12_ISO_SQL.read_text(encoding="utf-8")
        u_r9 = self.conn.execute("SELECT DISTINCT h3_res9::BIGINT AS c FROM tmp_wide12_spine ORDER BY 1 ASC").fetchnumpy()["c"]
        u_r8 = self.conn.execute("SELECT DISTINCT h3_res8::BIGINT AS c FROM tmp_wide12_spine ORDER BY 1 ASC").fetchnumpy()["c"]

        iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, int]] = {}
        uncov_origins_by_mode: Dict[str, Tuple[np.ndarray, int]] = {}
        for m_name, o_res in mode_res_map.items():
            col_key = _MODE_COL_KEY[m_name]
            c_mins = sorted({
                c_min for meta in slug_meta_list if meta["emit_individual_iso_cols"]
                for c_min, _ in self._parse_contour_pairs(meta[col_key])
            })
            if not c_mins:
                continue
            u_orig = u_r8 if o_res == 8 else u_r9
            num_orig = len(u_orig)
            orig_tbl = pa.table({"o_idx": pa.array(np.arange(num_orig, dtype=np.int32), type=pa.int32()), "origin_h3": pa.array(u_orig, type=pa.int64())})
            self.conn.register("v_wide12_iso_orig_arr", orig_tbl)
            try:
                self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_origins AS SELECT * FROM v_wide12_iso_orig_arr")
            finally:
                self.conn.unregister("v_wide12_iso_orig_arr")
            del orig_tbl
            uncov_sql = (
                f"SELECT DISTINCT o.o_idx::INTEGER AS o_idx, s.h3_res9::BIGINT AS target_h3 "
                f"FROM tmp_wide12_iso_origins o JOIN tmp_wide12_spine s ON o.origin_h3 = s.h3_res8 "
                f"ANTI JOIN (SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = 8) i "
                f"ON o.origin_h3 = i.origin_h3 WHERE s.h3_res9 > 0"
                if o_res == 8 else
                f"SELECT o.o_idx::INTEGER AS o_idx, o.origin_h3::BIGINT AS target_h3 FROM tmp_wide12_iso_origins o "
                f"ANTI JOIN (SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = 9) i "
                f"ON o.origin_h3 = i.origin_h3 WHERE o.origin_h3 > 0"
            )
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_uncovered_origins AS {uncov_sql}")
            uncov_idx = self.conn.execute("SELECT DISTINCT o_idx::INTEGER AS o_idx FROM tmp_wide12_iso_uncovered_origins").fetchnumpy()["o_idx"]
            if len(uncov_idx) > 0:
                uncov_mask = np.zeros(num_orig, dtype=bool)
                uncov_mask[uncov_idx] = True
                uncov_origins_by_mode[m_name] = (uncov_mask, o_res)
            single_cnt_proj = ", ".join(f"COALESCE(SUM(s.cnt_weight) FILTER (WHERE e.min_c <= {c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins)
            multi_cnt_proj = ", ".join(f"COALESCE(SUM(entity_weight) FILTER (WHERE min_c <= {c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins)
            sum_cnt_proj = ", ".join(f"COALESCE(SUM(c_{c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins)
            q_iso = self.render_sql(
                iso_tpl, iso_res9_expr=iso_expr, iso_target_col="i.target_res9", iso_target_res_filter="",
                m_name=m_name, origin_res=o_res, target_res=9, max_c_min=max(c_mins), r_res_m=174.4,
                o_lo=int(u_orig[0]) if num_orig > 0 else 0, o_hi=int(u_orig[-1]) if num_orig > 0 else 0,
                o_idx_lo=0, o_idx_hi=max(0, num_orig - 1),
                prev_c_case_sql="0", single_cnt_proj=single_cnt_proj, multi_cnt_proj=multi_cnt_proj, sum_cnt_proj=sum_cnt_proj,
            )
            try:
                iso_res = self.conn.execute(q_iso).fetchnumpy()
                o_idx_arr, s_idx_arr = iso_res["o_idx"], iso_res["slug_idx"]
                for c_min in c_mins:
                    mat = np.zeros((num_orig, num_slugs), dtype=np.int32)
                    if len(o_idx_arr) > 0:
                        mat[o_idx_arr, s_idx_arr] = iso_res[f"c_{c_min}"]
                    iso_mats[(m_name, c_min)] = (mat, o_res)
            finally:
                self.conn.execute("DROP TABLE IF EXISTS tmp_wide12_tier_edges;")
        return iso_mats, u_r9, u_r8, uncov_origins_by_mode

    def _assemble_wide_res12_arrow_tables(
        self: Any, num_r12: int, slug_meta_list: List[Dict[str, Any]], tt_edges_expr: Optional[str],
        bool_chunks_dir: Path, count_chunks_dir: Path, chunk_rows: int = _SPINE_CHUNK_ROWS,
    ) -> List[Tuple[str, str, int, str]]:
        """
        1. Precomputes Res 9 isochrone lookup matrices once and plans deterministic 4-mode columns.
        2. Streams disjoint Z-Order slices to pre-sorted ZSTD Parquet chunks [GLOBAL-ARC-43] [GLOBAL-ARC-50].
        """
        base_bool_cols = ["h3_res12", "h3_res11", "h3_res9", "h3_res8", "div_hash_id", "has_route_tram", "has_route_bus"]
        base_cnt_cols = ["h3_res12", "h3_res11", "h3_res9", "h3_res8", "div_hash_id", "total_local_buildings_count", "total_local_house_numbers_count", "total_local_bosa_units_count", "total_local_addresses_count", "total_local_pois_count"]
        num_slugs, local_metas = len(slug_meta_list), [m for m in slug_meta_list if m["emit_local_col"]]
        iso_col_specs: List[Tuple[str, str, int, str]] = []
        iso_plan: List[Tuple[str, int, int, int, str, str]] = []
        has_edges = bool(tt_edges_expr and self.get_relation_columns(tt_edges_expr))
        use_iso_mask = bool(self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"])
        profiles = load_valhalla_routing_profiles_csv(self.config)
        ordered_modes = tuple(str(p["mode"]) for p in profiles)
        iso_expr: Optional[str] = None
        iso_ctx: Dict[str, Any] = {}
        is_pyramid_v3 = False
        iso_modes_present: Set[str] = set()
        if num_slugs > 0 and use_iso_mask:
            iso_modes = tuple(str(p["mode"]) for p in profiles if p["is_isochrone_enabled"])
            iso_expr, iso_ctx, is_pyramid_v3 = self._resolve_pyramid_tiers_and_coords(iso_modes)
            if iso_expr is not None and is_pyramid_v3:
                iso_modes_present = set(iso_ctx["mode_tiers"].keys())
                logger.info(f"[REG-VAL-12] [REG-WIDE-01] Stage 52 pyramid v3 + signed radial offset active (tiers={ {m: [(o, t) for o, t, _ in tl] for m, tl in iso_ctx['mode_tiers'].items()} }).")
            elif iso_expr is not None and "mode_res_map" in iso_ctx and iso_ctx["mode_res_map"]:
                iso_modes_present = set(iso_ctx["mode_res_map"].keys())
                logger.info(f"[REG-VAL-12] [REG-WIDE-01] Stage 52 Res 9 isochrones mask active for modes={iso_ctx['mode_res_map']}.")

        iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, int]] = {}
        u_by_res: Dict[int, np.ndarray] = {}
        uncov_by_tier: Dict[Tuple[str, int], np.ndarray] = {}
        border_tier_meta: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
        fb_modes: List[str] = []
        edge_modes: Set[str] = set()
        if num_slugs > 0 and (bool(iso_modes_present) or (has_edges and tt_edges_expr is not None)):
            if has_edges and tt_edges_expr is not None:
                edge_modes = {str(r[0]) for r in self.conn.execute(f"SELECT DISTINCT mode FROM {tt_edges_expr}").fetchall() if r[0]}
            prof_modes: Set[str] = {str(p["mode"]) for p in profiles if p["is_matrix_routable"]} if has_edges else set()
            active_modes = [m for m in ordered_modes if m in (edge_modes | prof_modes | iso_modes_present)]
            if iso_expr is not None and is_pyramid_v3:
                iso_mats, u_by_res, uncov_by_tier, border_tier_meta = self._prepare_tier_core_and_borders(iso_expr, iso_ctx, num_slugs, slug_meta_list, active_modes)
            elif iso_expr is not None and iso_modes_present:
                m_res = {m: iso_ctx["mode_res_map"][m] for m in active_modes if m in iso_ctx["mode_res_map"]}
                iso_mats, u_r9, u_r8, uncov_leg = self._compute_res9_isochrone_matrices(iso_expr, m_res, num_slugs, slug_meta_list)
                u_by_res, uncov_by_tier = {9: u_r9, 8: u_r8}, {(m, o_r): mk for m, (mk, o_r) in uncov_leg.items()}
            if uncov_by_tier:
                logger.info(f"[REG-VAL-12] [REG-WIDE-01] Stage 52 uncovered iso origins={ {f'{m}_r{o_r}': int(mk.sum()) for (m, o_r), mk in uncov_by_tier.items()} } -> selective res12_tt_edges fallback (has_edges={has_edges}).")
            fb_modes = [m for m in active_modes if m not in iso_modes_present]
            for m_name in active_modes:
                col_key = _MODE_COL_KEY[m_name]
                all_c_mins = sorted({c_min for meta in slug_meta_list if meta["emit_individual_iso_cols"] for c_min, _ in self._parse_contour_pairs(meta[col_key])})
                for c_min in all_c_mins:
                    for meta in slug_meta_list:
                        if not meta["emit_individual_iso_cols"]:
                            continue
                        j, slug, f_kind = meta["slug_idx"], meta["tuple_slug"], meta["feature_kind"]
                        for pair_min, pair_dist in self._parse_contour_pairs(meta[col_key]):
                            if pair_min == c_min:
                                iso_plan.append((m_name, c_min, pair_dist, j, slug, f_kind))
                                iso_col_specs.append((slug, f_kind, c_min, m_name))
                                break

        rg_size, step = int(self.config["global.parquet_row_group_size"]), max(1, int(chunk_rows))
        for chunk_idx, start_idx in enumerate(range(0, num_r12, step)):
            end_idx = min(num_r12 - 1, start_idx + step - 1)
            spine_chunk = self.conn.execute(f"SELECT * FROM tmp_wide12_spine WHERE r12_idx BETWEEN {start_idx} AND {end_idx} ORDER BY r12_idx ASC").to_arrow_table()
            h3_r12_vec = spine_chunk.column("h3_res12").to_numpy(zero_copy_only=False)
            local_mat = self._compute_local_tuple_matrix(start_idx, end_idx, int(h3_r12_vec[0]), int(h3_r12_vec[-1]), num_slugs)
            orig_vecs_by_res: Dict[int, np.ndarray] = {
                res: spine_chunk.column(f"h3_res{res}").to_numpy(zero_copy_only=False)
                for res, u_arr in u_by_res.items() if iso_mats and len(u_arr) > 0
            }
            inv_by_res: Dict[int, np.ndarray] = {res: np.searchsorted(u_by_res[res], o_vec) for res, o_vec in orig_vecs_by_res.items()}
            border_deltas = self._apply_radial_offset_window_deltas(start_idx, end_idx, num_slugs, border_tier_meta, orig_vecs_by_res) if border_tier_meta else {}
            chunk_uncov: Dict[str, np.ndarray] = {}
            chunk_uncov_by_tier: Dict[Tuple[str, int], np.ndarray] = {}
            if has_edges and tt_edges_expr is not None and uncov_by_tier:
                for (m_name, o_res), u_mask in uncov_by_tier.items():
                    if m_name in edge_modes and o_res in inv_by_res:
                        m_vec = u_mask[inv_by_res[o_res]]
                        if m_vec.any():
                            chunk_uncov_by_tier[(m_name, o_res)] = m_vec
                            chunk_uncov[m_name] = (chunk_uncov[m_name] | m_vec) if m_name in chunk_uncov else m_vec
            chunk_fb_modes = list(fb_modes) + [m for m in chunk_uncov if m not in fb_modes]
            prof_mats = self._compute_mode_profile_matrices(tt_edges_expr, h3_r12_vec, start_idx, end_idx, num_slugs, slug_meta_list, chunk_fb_modes, uncov_masks=chunk_uncov or None) if (chunk_fb_modes and has_edges and tt_edges_expr is not None) else {}
            bool_names, bool_arrays = list(base_bool_cols), [spine_chunk.column(c) for c in base_bool_cols]
            cnt_names, cnt_arrays = list(base_cnt_cols), [spine_chunk.column(c) for c in base_cnt_cols]
            for meta in local_metas:
                col_vec = local_mat[:, meta["slug_idx"]]
                bool_arrays.append(pa.array(col_vec > 0, type=pa.bool_())); bool_names.append(f"has_{meta['tuple_slug']}")
                cnt_arrays.append(pa.array(col_vec, type=pa.int32())); cnt_names.append(f"{meta['tuple_slug']}_local_count")
            prev_by_ms: Dict[Tuple[str, int], np.ndarray] = {}
            for m_name, c_min, pair_dist, j, slug, _ in iso_plan:
                if (m_name, c_min) in iso_mats:
                    o_mat, o_res = iso_mats[(m_name, c_min)]
                    r12_vec = o_mat[inv_by_res[o_res], j] + (border_deltas[(m_name, c_min)][:, j] if (m_name, c_min) in border_deltas else 0)
                    if (m_name, o_res) in chunk_uncov_by_tier and (m_name, c_min, pair_dist) in prof_mats:
                        r12_vec = np.where(chunk_uncov_by_tier[(m_name, o_res)], np.maximum(r12_vec, prof_mats[(m_name, c_min, pair_dist)][:, j]), r12_vec)
                else:
                    r12_vec = prof_mats[(m_name, c_min, pair_dist)][:, j]
                if is_pyramid_v3:
                    ms_key = (m_name, j)
                    if ms_key in prev_by_ms:
                        r12_vec = np.maximum(prev_by_ms[ms_key], r12_vec)
                    prev_by_ms[ms_key] = r12_vec
                bool_arrays.append(pa.array(r12_vec > 0, type=pa.bool_())); bool_names.append(f"is_{slug}_{c_min}m_{m_name}")
                cnt_arrays.append(pa.array(r12_vec, type=pa.int32())); cnt_names.append(f"{slug}_{c_min}m_{m_name}_count")
            pq.write_table(pa.Table.from_arrays(bool_arrays, names=bool_names), (bool_chunks_dir / f"chunk_{chunk_idx:05d}.parquet").as_posix(), compression="ZSTD", row_group_size=rg_size)
            pq.write_table(pa.Table.from_arrays(cnt_arrays, names=cnt_names), (count_chunks_dir / f"chunk_{chunk_idx:05d}.parquet").as_posix(), compression="ZSTD", row_group_size=rg_size)
            prof_mats.clear(); border_deltas.clear(); del bool_arrays, cnt_arrays, local_mat, spine_chunk
        iso_mats.clear()
        return iso_col_specs
