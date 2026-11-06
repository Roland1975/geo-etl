# core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.mixins.base_processor import SchemaIntrospectionMixin

_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")


class TtMatrixTargetsPrepMixin(SchemaIntrospectionMixin):
    """
    [REG-VAL-05] & [GLOBAL-ARC-31] Prepares unique H3 Res 11 anchor sources (anchor_res11_h3_res12),
    Ring-K local targets, and parent Res 9 macro structural targets (anchor_res9_h3_res12).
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
        List[Tuple[int, float, float]],
        List[Tuple[int, float, float]],
    ]:
        """
        1. Executes 01_targets_and_parents.sql to build road magnets and local/macro targets.
        2. Builds stratified local Ring-K batches from unique anchor_res11_h3_res12 and macro parent batches.
        """
        hw_e = (
            hw_targets_expr
            if (hw_targets_expr and self.get_relation_columns(hw_targets_expr))
            else "(SELECT 0::BIGINT AS target_res12, 0::BIGINT AS target_res9, ''::VARCHAR AS target_slug, ''::VARCHAR AS entity_id, 0.0::DOUBLE AS x_3812, 0.0::DOUBLE AS y_3812, 0.0::DOUBLE AS lon, 0.0::DOUBLE AS lat WHERE 1=0)"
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
        top_tiles = [
            int(r[0])
            for r in self.conn.execute(
                f"SELECT m.h3_res9, COUNT(DISTINCT m.h3_res12) AS n_mag FROM tmp_tt_road_magnets m "
                f"GROUP BY 1 ORDER BY n_mag DESC, m.h3_res9 ASC {lim_clause}"
            ).fetchall()
        ]
        if not top_tiles:
            return [], [], []

        local_batches: List[Tuple[int, List[Tuple[int, float, float]], List[Tuple[int, float, float]]]] = []
        for r9 in top_tiles:
            srcs = [
                (int(r[0]), float(r[1]), float(r[2]))
                for r in self.conn.execute(
                    f"SELECT h3_res12, lon, lat FROM tmp_tt_road_magnets "
                    f"WHERE h3_res9 = {r9} AND h3_res12 IN ("
                    f"SELECT DISTINCT anchor_res11_h3_res12 FROM tmp_tt_road_magnets WHERE h3_res9 = {r9}"
                    f") ORDER BY h3_res12 LIMIT {max_src}"
                ).fetchall()
            ]
            q_tgts = (
                f"WITH ring AS (SELECT unnest(h3_grid_disk_udf({r9}::BIGINT, {ring_k}))::BIGINT AS r9_ring), "
                f"cand AS (SELECT t.target_res12, t.lon, t.lat, t.primary_slug, t.is_priority_slug, "
                f"ABS(t.lon - h3_cell_to_lng_udf({r9}::BIGINT)) + ABS(t.lat - h3_cell_to_lat_udf({r9}::BIGINT)) AS d_deg, "
                f"row_number() OVER (PARTITION BY t.primary_slug ORDER BY ABS(t.lon - h3_cell_to_lng_udf({r9}::BIGINT)) + ABS(t.lat - h3_cell_to_lat_udf({r9}::BIGINT)) ASC) AS slug_rk "
                f"FROM tmp_tt_unique_local_targets t JOIN ring rg ON t.target_res9 = rg.r9_ring) "
                f"SELECT target_res12, lon, lat FROM cand ORDER BY CASE WHEN is_priority_slug AND slug_rk <= 15 THEN 0 ELSE 1 END ASC, d_deg ASC LIMIT {max_loc_tgt}"
            )
            tgts = [(int(r[0]), float(r[1]), float(r[2])) for r in self.conn.execute(q_tgts).fetchall()]
            if srcs and tgts:
                local_batches.append((r9, srcs, tgts))

        tiles_in = ", ".join(str(t) for t in top_tiles)
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_tt_sampled_parents AS "
            f"SELECT m.h3_res9 AS parent_res9, FIRST(m.anchor_res9_h3_res12) AS anchor_res12, "
            f"FIRST(COALESCE(a.lon, m.lon)) AS lon, FIRST(COALESCE(a.lat, m.lat)) AS lat, "
            f"FIRST(COALESCE(a.x_3812, m.x_3812)) AS ax_3812, FIRST(COALESCE(a.y_3812, m.y_3812)) AS ay_3812 "
            f"FROM tmp_tt_road_magnets m LEFT JOIN tmp_tt_road_magnets a ON m.anchor_res9_h3_res12 = a.h3_res12 "
            f"WHERE m.h3_res9 IN ({tiles_in}) GROUP BY m.h3_res9"
        )
        macro_srcs = [(int(r[0]), float(r[2]), float(r[3])) for r in self.conn.execute("SELECT parent_res9, anchor_res12, lon, lat FROM tmp_tt_sampled_parents").fetchall()]
        macro_tgts = [(int(r[0]), float(r[1]), float(r[2])) for r in self.conn.execute(f"SELECT target_res12, lon, lat FROM tmp_tt_unique_macro_targets LIMIT {max_mac_tgt}").fetchall()]
        return local_batches, macro_srcs, macro_tgts
