# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb
import numpy as np
import pyarrow as pa

_WIDE12_SQL_DIR = Path("core/sql/build_wide_feature_table_res12")


class WideRes12TuplesMixin:
    """
    [REG-WIDE-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-45] Selects qualifying (subtype+class) tuples >= min_footprint_pct
    and computes 1NF local H3 Res 12 entity count matrices in NumPy/PyArrow.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _prepare_tuples_and_spine(
        self: Any, magnet_index_expr: str, magnet_features_expr: str
    ) -> Tuple[List[str], pa.Table]:
        """
        1. Evaluates Res 9 footprint % across all (subtype+class) tuples and filters >= min_footprint_pct.
        2. Builds the Z-Ordered H3 Res 12 spine Arrow table and pre-computes 1NF Res 12 entity_idx targets.
        """
        tot_r9_row = self.conn.execute(
            f"SELECT COUNT(DISTINCT h3_res9) FROM {magnet_index_expr} WHERE h3_res9 > 0"
        ).fetchone()
        tot_res9 = int(tot_r9_row[0]) if (tot_r9_row and tot_r9_row[0]) else 0
        min_pct = float(self.config["build_wide_feature_table_res12.min_footprint_pct"])

        s1 = (_WIDE12_SQL_DIR / "01_selected_tuples_and_spine.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                tot_res9=max(1, tot_res9),
                magnet_features_expr=magnet_features_expr,
                magnet_index_expr=magnet_index_expr,
                min_footprint_pct=min_pct,
            )
        )
        s2 = (_WIDE12_SQL_DIR / "02_reachable_counts.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                magnet_features_expr=magnet_features_expr,
                magnet_index_expr=magnet_index_expr,
            )
        )
        slug_list = [
            str(r[0])
            for r in self.conn.execute(
                "SELECT tuple_slug FROM tmp_wide12_selected_tuples ORDER BY slug_idx ASC"
            ).fetchall()
        ]
        spine_arrow = self.conn.execute("SELECT * FROM tmp_wide12_spine ORDER BY r12_idx ASC").to_arrow_table()
        return slug_list, spine_arrow

    def _compute_local_tuple_matrix(
        self,
        magnet_index_expr: str,
        magnet_features_expr: str,
        num_r12: int,
        num_slugs: int,
    ) -> np.ndarray:
        """
        1. Aggregates distinct 1NF entity_idx per (r12_idx, slug_idx) across features and road segments.
        2. Populates and returns a 2D int32 NumPy matrix (num_r12 x num_slugs).
        """
        local_mat = np.zeros((num_r12, num_slugs), dtype=np.int32)
        if num_r12 == 0 or num_slugs == 0:
            return local_mat
        q_local = (
            "SELECT s.r12_idx::INTEGER AS r12_idx, t.slug_idx::INTEGER AS slug_idx, "
            "COUNT(DISTINCT t.entity_idx)::INTEGER AS cnt "
            "FROM tmp_wide12_entity_res12_targets t "
            "JOIN tmp_wide12_spine s ON t.target_res12 = s.h3_res12 GROUP BY 1, 2"
        )
        local_pairs = self.conn.execute(q_local).fetchnumpy()
        if len(local_pairs["r12_idx"]) > 0:
            local_mat[local_pairs["r12_idx"], local_pairs["slug_idx"]] = local_pairs["cnt"]
        return local_mat
