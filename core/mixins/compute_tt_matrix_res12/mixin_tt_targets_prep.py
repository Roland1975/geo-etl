# core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py
# VERSION ID: 06

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.mixins.base_processor import SchemaIntrospectionMixin

_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")


class TtMatrixTargetsPrepMixin(SchemaIntrospectionMixin):
    """
    [REG-VAL-05], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 100% 1NF scalar preparation
    of H3 Res 8 routing blocks, H3 Res 11 anchor sources, 3-band (0-9km) local targets, and macro targets.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    @staticmethod
    def _assemble_flat_block_batches(
        conn: duckdb.DuckDBPyConnection, src_table: str, tgt_table: str
    ) -> List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]]:
        """1. Groups flat 1NF rows into LPT-sorted modal target dicts (pedestrian<=B1, bicycle<=B2, auto<=B3)."""
        srcs_by_blk: Dict[int, List[Tuple[int, float, float]]] = {}
        for r in conn.execute(f"SELECT block_res8, src_id, lon, lat FROM {src_table} ORDER BY block_res8, src_id").fetchall():
            srcs_by_blk.setdefault(int(r[0]), []).append((int(r[1]), float(r[2]), float(r[3])))
        tgts_by_blk: Dict[int, Dict[str, List[Tuple[int, float, float]]]] = {}
        for r in conn.execute(f"SELECT block_res8, tgt_id, lon, lat, band_id FROM {tgt_table} ORDER BY block_res8, tgt_id").fetchall():
            blk, pt, band = int(r[0]), (int(r[1]), float(r[2]), float(r[3])), int(r[4])
            m_dict = tgts_by_blk.setdefault(blk, {"pedestrian": [], "bicycle": [], "auto": []})
            if band == 1:
                m_dict["pedestrian"].append(pt)
            if band in (1, 2):
                m_dict["bicycle"].append(pt)
            m_dict["auto"].append(pt)
        batches = [
            (blk, s_list, tgts_by_blk[blk])
            for blk, s_list in srcs_by_blk.items()
            if s_list and tgts_by_blk.get(blk) and tgts_by_blk[blk]["auto"]
        ]
        batches.sort(key=lambda item: (-len(item[1]) * len(item[2]["auto"]), item[0]))
        return batches

    def _prepare_local_and_macro_batches(
        self: Any,
        magnet_index_expr: str,
        magnet_features_expr: str,
        hw_targets_expr: Optional[str],
    ) -> Tuple[
        List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]],
        List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]],
        List[Tuple[int, float, float]],
    ]:
        """
        1. Executes 01_targets_and_parents.sql to build 1NF road magnets and local/macro targets.
        2. Executes 04_block_batches.sql to select 3-band (0-9km) local and K=6 macro targets per h3_res8 block.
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
        lim_clause = f"LIMIT {max_tiles}" if max_tiles > 0 else ""
        s4 = (_TT_SQL_DIR / "04_block_batches.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s4,
                lim_clause=lim_clause,
                max_src=int(self.config["compute_tt_matrix_res12.max_sources_per_res9"]),
                band1_max_m=float(self.config["compute_tt_matrix_res12.local_band1_max_dist_m"]),
                band2_max_m=float(self.config["compute_tt_matrix_res12.local_band2_max_dist_m"]),
                band3_max_m=float(self.config["compute_tt_matrix_res12.local_band3_max_dist_m"]),
                knn_cat_quota=int(self.config["compute_tt_matrix_res12.knn_priority_cat_quota"]),
                band1_slug_max=int(self.config["compute_tt_matrix_res12.band1_max_per_slug"]),
                band2_slug_max=int(self.config["compute_tt_matrix_res12.band2_max_per_slug"]),
                band3_slug_max=int(self.config["compute_tt_matrix_res12.band3_max_per_slug"]),
                band1_share=float(self.config["compute_tt_matrix_res12.band1_target_share"]),
                band2_share=float(self.config["compute_tt_matrix_res12.band2_target_share"]),
                band3_share=float(self.config["compute_tt_matrix_res12.band3_target_share"]),
                max_loc_tgt=int(self.config["compute_tt_matrix_res12.max_local_targets"]),
                macro_cat_max=int(self.config["compute_tt_matrix_res12.macro_max_per_cat"]),
                max_mac_tgt=int(self.config["compute_tt_matrix_res12.max_macro_targets"]),
            )
        )
        res_p = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_sampled_parents").fetchone()
        if not res_p or int(res_p[0]) == 0:
            return [], [], []

        local_batches = self._assemble_flat_block_batches(
            self.conn, "tmp_tt_local_srcs_flat", "tmp_tt_local_tgts_flat"
        )
        macro_batches = self._assemble_flat_block_batches(
            self.conn, "tmp_tt_macro_srcs_flat", "tmp_tt_macro_tgts_flat"
        )
        parent_origins = [
            (int(r[0]), float(r[1]), float(r[2]))
            for r in self.conn.execute("SELECT parent_res9, lon, lat FROM tmp_tt_sampled_parents ORDER BY parent_res9").fetchall()
        ]
        return local_batches, macro_batches, parent_origins
