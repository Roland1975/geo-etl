# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py
# VERSION ID: 08

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import numpy as np
import pyarrow as pa

from core.utils.utils_execution import resolve_isochrones_res9_mask_info

logger = logging.getLogger(__name__)
_WIDE12_WIN_SQL = Path("core/sql/build_wide_feature_table_res12/03_window_reachability.sql")
_WIDE12_ISO_SQL = Path("core/sql/build_wide_feature_table_res12/05_res9_isochrone_reachability.sql")
_MODE_COL_KEY = {
    "pedestrian": "walk_contours_min_m",
    "bicycle": "bike_contours_min_m",
    "transit": "tc_contours_min_m",
    "auto": "auto_contours_min_m",
}


class WideRes12MatrixMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Assembles vectorized PyArrow boolean
    and integer count columns across 4 modes (pedestrian, bicycle, transit, auto) with min:dist_m bounds.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _parse_contour_pairs(raw_spec: str) -> List[Tuple[int, int]]:
        """1. Parses pipe-separated '<duration_min>:<max_dist_m>' tokens into sorted (c_min, c_dist_m) tuples."""
        clean = (raw_spec or "").strip()
        if not clean or clean.upper() == "OFF":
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
        self: Any,
        tt_edges_expr: str,
        h3_r12_vec: np.ndarray,
        num_r12: int,
        num_slugs: int,
        slug_meta_list: List[Dict[str, Any]],
        active_modes: List[str],
    ) -> Dict[Tuple[str, int, int], np.ndarray]:
        """
        1. Collects all distinct (c_min, c_dist_m) contour pairs per active mode across qualifying tuples.
        2. Evaluates all contours in a single pass per mode and Z-Order window using DISTINCT_ENTITY_ID keys.
        """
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
            (m_name, c_min, c_dist): np.zeros((num_r12, num_slugs), dtype=np.int32)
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
            for start_idx in range(0, num_r12, window_size):
                end_idx = min(num_r12 - 1, start_idx + window_size - 1)
                r12_lo, r12_hi = int(h3_r12_vec[start_idx]), int(h3_r12_vec[end_idx])
                q_win = self.render_sql(
                    win_tpl,
                    tt_edges_expr=tt_edges_expr,
                    start_idx=start_idx,
                    end_idx=end_idx,
                    r12_lo=r12_lo,
                    r12_hi=r12_hi,
                    m_name=m_name,
                    max_sec=max_sec,
                    max_dist_m=max_dist_m,
                    cnt_proj=cnt_proj,
                )
                win_res = self.conn.execute(q_win).fetchnumpy()
                if len(win_res["r12_idx"]) > 0:
                    r_idx, s_idx = win_res["r12_idx"], win_res["slug_idx"]
                    for c_min, c_dist in p_list:
                        prof_mats[(m_name, c_min, c_dist)][r_idx, s_idx] = win_res[f"c_{c_min}_{c_dist}"]
        return prof_mats

    def _compute_res9_isochrone_matrices(
        self: Any,
        iso_path: Path,
        mode_res_map: Dict[str, int],
        spine_arrow: pa.Table,
        num_slugs: int,
        slug_meta_list: List[Dict[str, Any]],
    ) -> Dict[Tuple[str, int], Tuple[np.ndarray, np.ndarray]]:
        """1. Aggregates K=inf Res 9 isochrone reachability at origin_h3 grain with self-reflexive border fallback [REG-VAL-12]."""
        iso_tpl = _WIDE12_ISO_SQL.read_text(encoding="utf-8")
        iso_expr = f"read_parquet('{iso_path.as_posix()}')"
        spine_r9 = spine_arrow.column("h3_res9").to_numpy(zero_copy_only=False)
        spine_r8 = spine_arrow.column("h3_res8").to_numpy(zero_copy_only=False)
        u_r9, inv_r9 = np.unique(spine_r9, return_inverse=True)
        u_r8, inv_r8 = np.unique(spine_r8, return_inverse=True)

        iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, np.ndarray]] = {}
        for m_name, o_res in mode_res_map.items():
            col_key = _MODE_COL_KEY[m_name]
            c_mins = sorted({
                c_min
                for meta in slug_meta_list if meta["emit_individual_iso_cols"]
                for c_min, _ in self._parse_contour_pairs(meta[col_key])
            })
            if not c_mins:
                continue
            u_orig, spine_inv = (u_r8, inv_r8) if o_res == 8 else (u_r9, inv_r9)
            num_orig = len(u_orig)
            orig_tbl = pa.table({
                "o_idx": pa.array(np.arange(num_orig, dtype=np.int32), type=pa.int32()),
                "origin_h3": pa.array(u_orig, type=pa.int64()),
            })
            self.conn.register("v_wide12_iso_orig_arr", orig_tbl)
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_origins AS SELECT * FROM v_wide12_iso_orig_arr")
            self.conn.unregister("v_wide12_iso_orig_arr")
            if o_res == 8:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_uncovered_origins AS "
                    f"SELECT DISTINCT o.o_idx::INTEGER AS o_idx, s.h3_res9::BIGINT AS target_res9 "
                    f"FROM tmp_wide12_iso_origins o JOIN tmp_wide12_spine s ON o.origin_h3 = s.h3_res8 "
                    f"ANTI JOIN (SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = 8) i "
                    f"ON o.origin_h3 = i.origin_h3 WHERE s.h3_res9 > 0"
                )
            else:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_wide12_iso_uncovered_origins AS "
                    f"SELECT o.o_idx::INTEGER AS o_idx, o.origin_h3::BIGINT AS target_res9 "
                    f"FROM tmp_wide12_iso_origins o "
                    f"ANTI JOIN (SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = 9) i "
                    f"ON o.origin_h3 = i.origin_h3 WHERE o.origin_h3 > 0"
                )
            single_cnt_proj = ", ".join(
                f"COALESCE(SUM(s.cnt_weight) FILTER (WHERE e.min_c <= {c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins
            )
            multi_cnt_proj = ", ".join(
                f"COALESCE(SUM(entity_weight) FILTER (WHERE min_c <= {c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins
            )
            sum_cnt_proj = ", ".join(f"COALESCE(SUM(c_{c_min}), 0)::INTEGER AS c_{c_min}" for c_min in c_mins)
            q_iso = self.render_sql(
                iso_tpl,
                iso_res9_expr=iso_expr,
                m_name=m_name,
                origin_res=o_res,
                max_c_min=max(c_mins),
                single_cnt_proj=single_cnt_proj,
                multi_cnt_proj=multi_cnt_proj,
                sum_cnt_proj=sum_cnt_proj,
            )
            iso_res = self.conn.execute(q_iso).fetchnumpy()
            o_idx_arr, s_idx_arr = iso_res["o_idx"], iso_res["slug_idx"]
            for c_min in c_mins:
                mat = np.zeros((num_orig, num_slugs), dtype=np.int32)
                if len(o_idx_arr) > 0:
                    mat[o_idx_arr, s_idx_arr] = iso_res[f"c_{c_min}"]
                iso_mats[(m_name, c_min)] = (mat, spine_inv)
        return iso_mats

    def _assemble_wide_res12_arrow_tables(
        self: Any,
        spine_arrow: pa.Table,
        slug_meta_list: List[Dict[str, Any]],
        local_mat: np.ndarray,
        tt_edges_expr: Optional[str],
    ) -> Tuple[pa.Table, pa.Table, List[Tuple[str, str, int, str]]]:
        """
        1. Appends local has_<slug> and <slug>_local_count columns (individual tuples + macro_cat_* groups).
        2. Appends 4-mode deduplicated reachability columns per (mode, contour) via Res 9 mask or res12_tt_edges fallback.
        """
        bool_arrays: List[pa.Array] = [
            spine_arrow.column("h3_res12"), spine_arrow.column("h3_res11"),
            spine_arrow.column("h3_res9"), spine_arrow.column("h3_res8"),
            spine_arrow.column("div_hash_id"), spine_arrow.column("has_route_tram"),
            spine_arrow.column("has_route_bus"),
        ]
        bool_names: List[str] = ["h3_res12", "h3_res11", "h3_res9", "h3_res8", "div_hash_id", "has_route_tram", "has_route_bus"]
        cnt_arrays: List[pa.Array] = [
            spine_arrow.column("h3_res12"), spine_arrow.column("h3_res11"),
            spine_arrow.column("h3_res9"), spine_arrow.column("h3_res8"),
            spine_arrow.column("div_hash_id"), spine_arrow.column("total_local_buildings_count"),
            spine_arrow.column("total_local_house_numbers_count"), spine_arrow.column("total_local_bosa_units_count"),
            spine_arrow.column("total_local_addresses_count"), spine_arrow.column("total_local_pois_count"),
        ]
        cnt_names: List[str] = [
            "h3_res12", "h3_res11", "h3_res9", "h3_res8", "div_hash_id",
            "total_local_buildings_count", "total_local_house_numbers_count",
            "total_local_bosa_units_count", "total_local_addresses_count", "total_local_pois_count",
        ]
        num_r12 = spine_arrow.num_rows
        num_slugs = len(slug_meta_list)
        for meta in slug_meta_list:
            if not meta["emit_local_col"]:
                continue
            j = meta["slug_idx"]
            slug = meta["tuple_slug"]
            col_vec = local_mat[:, j]
            bool_arrays.append(pa.array(col_vec > 0, type=pa.bool_()))
            bool_names.append(f"has_{slug}")
            cnt_arrays.append(pa.array(col_vec, type=pa.int32()))
            cnt_names.append(f"{slug}_local_count")

        iso_col_specs: List[Tuple[str, str, int, str]] = []
        has_edges = bool(tt_edges_expr and self.get_relation_columns(tt_edges_expr))
        use_iso_mask = bool(self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"])
        iso_path: Optional[Path] = None
        mode_res_map: Dict[str, int] = {}
        if num_slugs > 0 and use_iso_mask:
            iso_path, mode_res_map = resolve_isochrones_res9_mask_info(
                self.conn, self.config, ("pedestrian", "bicycle", "transit", "auto"), "tmp_wide12_spine", "h3_res9", "h3_res8"
            )
            if iso_path is not None and mode_res_map:
                logger.info(f"[REG-VAL-12] [REG-WIDE-01] Stage 52 Res 9 isochrones mask active for modes={mode_res_map}.")

        if num_slugs > 0 and (bool(mode_res_map) or (has_edges and tt_edges_expr is not None)):
            edge_modes: Set[str] = (
                {str(r[0]) for r in self.conn.execute(f"SELECT DISTINCT mode FROM {tt_edges_expr}").fetchall() if r[0]}
                if (has_edges and tt_edges_expr is not None) else set()
            )
            prof_modes: Set[str] = {str(p["mode"]) for p in self.config["global.routing_profiles"]} if has_edges else set()
            present_modes = edge_modes | prof_modes | set(mode_res_map.keys())
            active_modes = [m for m in ("pedestrian", "bicycle", "transit", "auto") if m in present_modes]

            iso_mats: Dict[Tuple[str, int], Tuple[np.ndarray, np.ndarray]] = {}
            if iso_path is not None and mode_res_map:
                iso_mats = self._compute_res9_isochrone_matrices(
                    iso_path, {m: mode_res_map[m] for m in active_modes if m in mode_res_map},
                    spine_arrow, num_slugs, slug_meta_list,
                )
            fb_modes = [m for m in active_modes if m not in mode_res_map]
            prof_mats: Dict[Tuple[str, int, int], np.ndarray] = {}
            if fb_modes and has_edges and tt_edges_expr is not None:
                h3_r12_vec = spine_arrow.column("h3_res12").to_numpy(zero_copy_only=False)
                prof_mats = self._compute_mode_profile_matrices(
                    tt_edges_expr, h3_r12_vec, num_r12, num_slugs, slug_meta_list, fb_modes
                )
            for m_name in active_modes:
                col_key = _MODE_COL_KEY[m_name]
                all_c_mins = sorted({
                    c_min
                    for meta in slug_meta_list if meta["emit_individual_iso_cols"]
                    for c_min, _ in self._parse_contour_pairs(meta[col_key])
                })
                for c_min in all_c_mins:
                    for meta in slug_meta_list:
                        if not meta["emit_individual_iso_cols"]:
                            continue
                        j, slug, f_kind = meta["slug_idx"], meta["tuple_slug"], meta["feature_kind"]
                        for pair_min, pair_dist in self._parse_contour_pairs(meta[col_key]):
                            if pair_min == c_min:
                                if (m_name, pair_min) in iso_mats:
                                    o_mat, o_inv = iso_mats[(m_name, pair_min)]
                                    r12_vec = o_mat[o_inv, j]
                                else:
                                    r12_vec = prof_mats[(m_name, pair_min, pair_dist)][:, j]
                                bool_arrays.append(pa.array(r12_vec > 0, type=pa.bool_()))
                                bool_names.append(f"is_{slug}_{c_min}m_{m_name}")
                                cnt_arrays.append(pa.array(r12_vec, type=pa.int32()))
                                cnt_names.append(f"{slug}_{c_min}m_{m_name}_count")
                                iso_col_specs.append((slug, f_kind, c_min, m_name))
                                break

        return (
            pa.Table.from_arrays(bool_arrays, names=bool_names),
            pa.Table.from_arrays(cnt_arrays, names=cnt_names),
            iso_col_specs,
        )
