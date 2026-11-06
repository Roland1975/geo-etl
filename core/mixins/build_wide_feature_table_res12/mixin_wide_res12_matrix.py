# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py
# VERSION ID: 04

from typing import Any, Dict, List, Optional, Tuple
import duckdb
import numpy as np
import pyarrow as pa


class WideRes12MatrixMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50] Assembles vectorized PyArrow boolean
    and integer count columns via single-pass Z-Order windowed aggregations over res12_tt_edges.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _compute_mode_profile_matrices(
        self,
        tt_edges_expr: str,
        h3_r12_vec: np.ndarray,
        num_r12: int,
        num_slugs: int,
    ) -> Dict[Tuple[str, int], np.ndarray]:
        """
        1. Groups routing_profiles by mode and partitions the H3 Res 12 spine into Z-Order windows.
        2. Evaluates all contours (5m/10m/15m) in a single pass per mode using integer entity_idx keys.
        """
        mode_contours: Dict[str, List[int]] = {}
        for p in self.config["global.routing_profiles"]:
            m_name, c_min = str(p["mode"]), int(p["contour"])
            if c_min not in mode_contours.setdefault(m_name, []):
                mode_contours[m_name].append(c_min)

        prof_mats: Dict[Tuple[str, int], np.ndarray] = {
            (m_name, c_min): np.zeros((num_r12, num_slugs), dtype=np.int32)
            for m_name, c_list in mode_contours.items()
            for c_min in c_list
        }
        window_size = 15000
        for m_name, c_list in mode_contours.items():
            sorted_c = sorted(c_list)
            max_sec = max(sorted_c) * 60
            cnt_proj = ", ".join(
                f"COUNT(*) FILTER (WHERE min_tt <= {c_val * 60})::INTEGER AS c_{c_val}"
                for c_val in sorted_c
            )
            for start_idx in range(0, num_r12, window_size):
                end_idx = min(num_r12 - 1, start_idx + window_size - 1)
                r12_lo, r12_hi = int(h3_r12_vec[start_idx]), int(h3_r12_vec[end_idx])
                q_win = (
                    f"WITH win_min AS (SELECT s.r12_idx::INTEGER AS r12_idx, t.slug_idx::SMALLINT AS slug_idx, t.entity_idx, MIN(e.travel_time_sec)::SMALLINT AS min_tt "
                    f"FROM {tt_edges_expr} e JOIN tmp_wide12_spine s ON e.origin_res12 = s.h3_res12 JOIN tmp_wide12_entity_res12_targets t ON e.target_res12 = t.target_res12 "
                    f"WHERE s.r12_idx BETWEEN {start_idx} AND {end_idx} AND e.origin_res12 BETWEEN {r12_lo} AND {r12_hi} AND e.mode = '{m_name}' AND e.travel_time_sec <= {max_sec} GROUP BY 1, 2, 3) "
                    f"SELECT r12_idx, slug_idx::INTEGER AS slug_idx, {cnt_proj} FROM win_min GROUP BY 1, 2"
                )
                win_res = self.conn.execute(q_win).fetchnumpy()
                if len(win_res["r12_idx"]) > 0:
                    r_idx, s_idx = win_res["r12_idx"], win_res["slug_idx"]
                    for c_val in sorted_c:
                        prof_mats[(m_name, c_val)][r_idx, s_idx] = win_res[f"c_{c_val}"]
        return prof_mats

    def _assemble_wide_res12_arrow_tables(
        self: Any,
        spine_arrow: pa.Table,
        slug_list: List[str],
        local_mat: np.ndarray,
        tt_edges_expr: Optional[str],
    ) -> Tuple[pa.Table, pa.Table]:
        """
        1. Appends local has_<slug> and <slug>_local_count columns from local_mat.
        2. Appends deduplicated H3 Res 12 reachability per (mode, contour) in exact profile order.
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
        num_slugs = len(slug_list)
        for j, slug in enumerate(slug_list):
            col_vec = local_mat[:, j]
            bool_arrays.append(pa.array(col_vec > 0, type=pa.bool_()))
            bool_names.append(f"has_{slug}")
            cnt_arrays.append(pa.array(col_vec, type=pa.int32()))
            cnt_names.append(f"{slug}_local_count")

        has_edges = bool(tt_edges_expr and self.get_relation_columns(tt_edges_expr))
        if num_slugs > 0 and has_edges and tt_edges_expr is not None:
            h3_r12_vec = spine_arrow.column("h3_res12").to_numpy(zero_copy_only=False)
            prof_mats = self._compute_mode_profile_matrices(tt_edges_expr, h3_r12_vec, num_r12, num_slugs)
            for p in self.config["global.routing_profiles"]:
                mode, contour = str(p["mode"]), int(p["contour"])
                prof_mat = prof_mats[(mode, contour)]
                for j, slug in enumerate(slug_list):
                    r12_vec = prof_mat[:, j]
                    bool_arrays.append(pa.array(r12_vec > 0, type=pa.bool_()))
                    bool_names.append(f"is_{slug}_{contour}m_{mode}")
                    cnt_arrays.append(pa.array(r12_vec, type=pa.int32()))
                    cnt_names.append(f"{slug}_{contour}m_{mode}_count")

        return pa.Table.from_arrays(bool_arrays, names=bool_names), pa.Table.from_arrays(cnt_arrays, names=cnt_names)
