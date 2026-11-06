# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb
import numpy as np
import pyarrow as pa

_WIDE12_SQL_DIR = Path("core/sql/wide_feature_table_res12")


class WideRes12TuplesMixin:
    """
    [REG-WIDE-01] & [GLOBAL-ARC-31] Selects qualifying (subtype+class) tuples >= min_footprint_pct
    and computes local H3 Res 12 entity count matrices in NumPy/PyArrow.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _prepare_tuples_and_spine(
        self, magnet_index_expr: str, magnet_features_expr: str
    ) -> Tuple[List[str], pa.Table]:
        """
        1. Evaluates Res 9 footprint % across all (subtype+class) tuples and filters >= min_footprint_pct.
        2. Builds the Z-Ordered H3 Res 12 spine Arrow table and pre-computes Res 9 entity spans.
        """
        tot_r9_row = self.conn.execute(
            f"SELECT COUNT(DISTINCT h3_res9) FROM {magnet_index_expr} WHERE h3_res9 > 0"
        ).fetchone()
        tot_res9 = int(tot_r9_row[0]) if (tot_r9_row and tot_r9_row[0]) else 0
        min_pct = float(self.config["build_wide_feature_table_res12.min_footprint_pct"])

        s1 = (_WIDE12_SQL_DIR / "01_selected_tuples_and_spine.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s1.format(
                tot_res9=max(1, tot_res9),
                magnet_features_expr=magnet_features_expr,
                magnet_index_expr=magnet_index_expr,
                min_footprint_pct=min_pct,
            )
        )
        s2 = (_WIDE12_SQL_DIR / "02_local_and_res9_entity_spans.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s2.format(magnet_features_expr=magnet_features_expr, magnet_index_expr=magnet_index_expr)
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
        1. Aggregates distinct entities per (r12_idx, slug_idx) across features and road segments.
        2. Populates and returns a 2D int32 NumPy matrix (num_r12 x num_slugs).
        """
        local_mat = np.zeros((num_r12, num_slugs), dtype=np.int32)
        if num_r12 == 0 or num_slugs == 0:
            return local_mat
        q_local = (
            f"WITH events AS (SELECT unnest(f.magnet_ids) AS magnet_id, st.slug_idx, f.entity_id FROM {magnet_features_expr} f JOIN tmp_wide12_selected_tuples st ON f.tuple_slug = st.tuple_slug WHERE f.magnet_ids IS NOT NULL AND len(f.magnet_ids) > 0 "
            f"UNION ALL SELECT m.magnet_id, st.slug_idx, m.segment_id AS entity_id FROM {magnet_index_expr} m JOIN tmp_wide12_selected_tuples st ON LOWER(REGEXP_REPLACE('road_' || m.road_class || '__' || m.road_subclass, '[^a-zA-Z0-9_]+', '_', 'g')) = st.tuple_slug) "
            f"SELECT s.r12_idx::INTEGER AS r12_idx, e.slug_idx::INTEGER AS slug_idx, COUNT(DISTINCT e.entity_id)::INTEGER AS cnt FROM events e JOIN {magnet_index_expr} m ON e.magnet_id = m.magnet_id JOIN tmp_wide12_spine s ON m.h3_res12 = s.h3_res12 GROUP BY 1, 2"
        )
        local_pairs = self.conn.execute(q_local).fetchnumpy()
        if len(local_pairs["r12_idx"]) > 0:
            local_mat[local_pairs["r12_idx"], local_pairs["slug_idx"]] = local_pairs["cnt"]
        return local_mat
