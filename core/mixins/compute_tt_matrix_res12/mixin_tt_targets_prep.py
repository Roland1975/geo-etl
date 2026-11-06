# core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py
# VERSION ID: 04

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.mixins.base_processor import SchemaIntrospectionMixin

_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")


class TtMatrixTargetsPrepMixin(SchemaIntrospectionMixin):
    """
    [REG-VAL-05], [GLOBAL-ARC-31] & [GLOBAL-ARC-49] 100% vectorized preparation of H3 Res 8 routing blocks,
    unique H3 Res 11 anchor sources, Ring-K local targets, and K=8 closest macro targets per category.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _prepare_local_and_macro_batches(
        self: Any,
        magnet_index_expr: str,
        magnet_features_expr: str,
        hw_targets_expr: Optional[str],
    ) -> Tuple[
        List[Tuple[int, List[Tuple[int, float, float]], List[Tuple[int, float, float]]]],
        List[Tuple[int, List[Tuple[int, float, float]], List[Tuple[int, float, float]]]],
        List[Tuple[int, float, float]],
    ]:
        """
        1. Executes 01_targets_and_parents.sql to build road magnets and local/macro targets.
        2. Executes 04_block_batches.sql to vectorize local Ring-K and K=8 macro target selection per h3_res8 block.
        """
        hw_e = (
            hw_targets_expr
            if (hw_targets_expr and self.get_relation_columns(hw_targets_expr))
            else "(SELECT 0::BIGINT AS target_res12, 0::BIGINT AS target_res9, 0::BIGINT AS target_res8, ''::VARCHAR AS target_slug, ''::VARCHAR AS entity_id, 0.0::DOUBLE AS x_3812, 0.0::DOUBLE AS y_3812, 0.0::DOUBLE AS lon, 0.0::DOUBLE AS lat WHERE 1=0)"
        )
        s1 = (_TT_SQL_DIR / "01_targets_and_parents.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnet_index_expr=magnet_index_expr,
                magnet_features_expr=magnet_features_expr,
                hw_targets_expr=hw_e,
            )
        )

        max_tiles = int(self.config["compute_tt_matrix_res12.max_res9_tiles"])
        ring_k = int(self.config["compute_tt_matrix_res12.local_ring_k"])
        max_src = int(self.config["compute_tt_matrix_res12.max_sources_per_res9"])
        max_loc_tgt = int(self.config["compute_tt_matrix_res12.max_local_targets"])
        max_mac_tgt = int(self.config["compute_tt_matrix_res12.max_macro_targets"])
        lim_clause = f"LIMIT {max_tiles}" if max_tiles > 0 else ""

        s4 = (_TT_SQL_DIR / "04_block_batches.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s4,
                lim_clause=lim_clause,
                max_src=max_src,
                ring_k=ring_k,
                max_loc_tgt=max_loc_tgt,
                max_mac_tgt=max_mac_tgt,
            )
        )
        res_p = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_sampled_parents").fetchone()
        if not res_p or int(res_p[0]) == 0:
            return [], [], []

        local_batches = [
            (
                int(r[0]),
                [(int(s["id"]), float(s["lon"]), float(s["lat"])) for s in r[1]],
                [(int(t["id"]), float(t["lon"]), float(t["lat"])) for t in r[2]],
            )
            for r in self.conn.execute("SELECT block_res8, srcs, tgts FROM tmp_tt_local_batches").fetchall()
            if r[1] and r[2]
        ]
        macro_batches = [
            (
                int(r[0]),
                [(int(s["id"]), float(s["lon"]), float(s["lat"])) for s in r[1]],
                [(int(t["id"]), float(t["lon"]), float(t["lat"])) for t in r[2]],
            )
            for r in self.conn.execute("SELECT block_res8, m_srcs, m_tgts FROM tmp_tt_macro_batches").fetchall()
            if r[1] and r[2]
        ]
        parent_origins = [
            (int(r[0]), float(r[1]), float(r[2]))
            for r in self.conn.execute("SELECT parent_res9, lon, lat FROM tmp_tt_sampled_parents ORDER BY parent_res9").fetchall()
        ]
        return local_batches, macro_batches, parent_origins
