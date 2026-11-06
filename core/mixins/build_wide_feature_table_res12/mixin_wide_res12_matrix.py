# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py
# VERSION ID: 02

from typing import Any, Dict, List, Optional, Tuple
import duckdb
import numpy as np
import pyarrow as pa


class WideRes12MatrixMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Assembles vectorized PyArrow boolean
    and integer count columns across all routing profiles directly from res12_tt_edges.parquet.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _assemble_wide_res12_arrow_tables(
        self: Any,
        spine_arrow: pa.Table,
        slug_list: List[str],
        local_mat: np.ndarray,
        tt_edges_expr: Optional[str],
    ) -> Tuple[pa.Table, pa.Table]:
        """
        1. Appends local has_<slug> and <slug>_local_count columns from local_mat.
        2. Evaluates deduplicated H3 Res 12 reachability per (mode, contour) via res12_tt_edges.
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
        if num_slugs > 0 and has_edges:
            for p in self.config["global.routing_profiles"]:
                mode, contour = str(p["mode"]), int(p["contour"])
                max_sec = contour * 60
                q_reach = (
                    f"SELECT s.r12_idx::INTEGER AS r12_idx, t.slug_idx::INTEGER AS slug_idx, "
                    f"COUNT(DISTINCT t.entity_id)::INTEGER AS cnt "
                    f"FROM {tt_edges_expr} e "
                    f"JOIN tmp_wide12_spine s ON e.origin_res12 = s.h3_res12 "
                    f"JOIN tmp_wide12_entity_res12_targets t ON e.target_res12 = t.target_res12 "
                    f"WHERE e.mode = '{mode}' AND e.travel_time_sec <= {max_sec} "
                    f"GROUP BY 1, 2"
                )
                reach_pairs = self.conn.execute(q_reach).fetchnumpy()
                prof_mat = np.zeros((num_r12, num_slugs), dtype=np.int32)
                if len(reach_pairs["r12_idx"]) > 0:
                    prof_mat[reach_pairs["r12_idx"], reach_pairs["slug_idx"]] = reach_pairs["cnt"]
                for j, slug in enumerate(slug_list):
                    r12_vec = prof_mat[:, j]
                    bool_arrays.append(pa.array(r12_vec > 0, type=pa.bool_()))
                    bool_names.append(f"is_{slug}_{contour}m_{mode}")
                    cnt_arrays.append(pa.array(r12_vec, type=pa.int32()))
                    cnt_names.append(f"{slug}_{contour}m_{mode}_count")

        return pa.Table.from_arrays(bool_arrays, names=bool_names), pa.Table.from_arrays(cnt_arrays, names=cnt_names)
