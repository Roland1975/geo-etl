# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb
import numpy as np
import pyarrow as pa

_WIDE12_SQL_DIR = Path("core/sql/wide_feature_table_res12")


class WideRes12MatrixMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] Assembles vectorized PyArrow boolean
    and integer count columns across all routing profiles and registers DuckDB output tables.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _assemble_wide_res12_arrow_tables(
        self,
        spine_arrow: pa.Table,
        slug_list: List[str],
        local_mat: np.ndarray,
        polyfill_exprs: Dict[Tuple[str, int], str],
    ) -> Tuple[pa.Table, pa.Table]:
        """
        1. Appends local has_<slug> and <slug>_local_count columns from local_mat.
        2. Evaluates anti-double-counted isochrone reachability per profile via NumPy fancy indexing.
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
        num_slugs = len(slug_list)
        for j, slug in enumerate(slug_list):
            col_vec = local_mat[:, j]
            bool_arrays.append(pa.array(col_vec > 0, type=pa.bool_()))
            bool_names.append(f"has_{slug}")
            cnt_arrays.append(pa.array(col_vec, type=pa.int32()))
            cnt_names.append(f"{slug}_local_count")

        if num_slugs > 0 and polyfill_exprs:
            r9_np = spine_arrow.column("h3_res9").to_numpy()
            r8_np = spine_arrow.column("h3_res8").to_numpy()
            uniq_r9, inv_r9 = np.unique(r9_np, return_inverse=True)
            uniq_r8, inv_r8 = np.unique(r8_np, return_inverse=True)
            self.conn.register("v_wide12_uniq_r9", pa.Table.from_pydict({"origin_h3_cell": uniq_r9, "o_idx": np.arange(len(uniq_r9), dtype=np.int32)}))
            self.conn.register("v_wide12_uniq_r8", pa.Table.from_pydict({"origin_h3_cell": uniq_r8, "o_idx": np.arange(len(uniq_r8), dtype=np.int32)}))
            s3_tpl = (_WIDE12_SQL_DIR / "03_profile_iso_counts.sql").read_text(encoding="utf-8")

            for p in self.config["global.routing_profiles"]:
                mode, contour = str(p["mode"]), int(p["contour"])
                if (mode, contour) not in polyfill_exprs:
                    continue
                orig_res = int(p["origin_res"]) if "origin_res" in p else 9
                orig_view = "v_wide12_uniq_r8" if orig_res == 8 else "v_wide12_uniq_r9"
                num_orig = len(uniq_r8) if orig_res == 8 else len(uniq_r9)
                inv_map = inv_r8 if orig_res == 8 else inv_r9
                iso_pairs = self.conn.execute(s3_tpl.format(iso_expr=polyfill_exprs[(mode, contour)], orig_view=orig_view)).fetchnumpy()
                prof_mat = np.zeros((num_orig, num_slugs), dtype=np.int32)
                if len(iso_pairs["o_idx"]) > 0:
                    prof_mat[iso_pairs["o_idx"], iso_pairs["slug_idx"]] = iso_pairs["cnt"]
                for j, slug in enumerate(slug_list):
                    r12_vec = prof_mat[inv_map, j]
                    bool_arrays.append(pa.array(r12_vec > 0, type=pa.bool_()))
                    bool_names.append(f"is_{slug}_{contour}m_{mode}")
                    cnt_arrays.append(pa.array(r12_vec, type=pa.int32()))
                    cnt_names.append(f"{slug}_{contour}m_{mode}_count")

            self.conn.unregister("v_wide12_uniq_r9")
            self.conn.unregister("v_wide12_uniq_r8")

        return pa.Table.from_arrays(bool_arrays, names=bool_names), pa.Table.from_arrays(cnt_arrays, names=cnt_names)
