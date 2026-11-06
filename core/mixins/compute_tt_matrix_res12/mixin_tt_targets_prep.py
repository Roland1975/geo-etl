# core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.mixins.base_processor import SchemaIntrospectionMixin

_TT_SQL_DIR = Path("core/sql/tt_matrix_res12")


class TtMatrixTargetsPrepMixin(SchemaIntrospectionMixin):
    """
    [REG-VAL-05] & [GLOBAL-ARC-31] Prepares H3 Res 12 road magnet sources, Ring-K local targets,
    and parent Res 9 macro structural targets from super_magnet_store artifacts.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _prepare_local_and_macro_batches(
        self,
        magnet_index_expr: str,
        magnet_features_expr: str,
        hw_targets_expr: Optional[str],
        orig_res9_expr: Optional[str],
    ) -> Tuple[
        List[Tuple[int, List[Tuple[int, float, float]], List[Tuple[int, float, float]]]],
        List[Tuple[int, float, float]],
        List[Tuple[int, float, float]],
    ]:
        """
        1. Executes 01_magnets_and_local_features.sql and 02_macro_and_unique_targets.sql.
        2. Builds stratified local Ring-K batches per Res 9 tile and macro parent batches.
        """
        s1 = (_TT_SQL_DIR / "01_magnets_and_local_features.sql").read_text(encoding="utf-8")
        self.conn.execute(
            s1.format(magnet_index_expr=magnet_index_expr, magnet_features_expr=magnet_features_expr)
        )
        hw_e = (
            hw_targets_expr
            if (hw_targets_expr and self.get_relation_columns(hw_targets_expr))
            else "(SELECT 0::BIGINT AS target_res12, 0::BIGINT AS target_res9, ''::VARCHAR AS target_slug, ''::VARCHAR AS entity_id, 0.0::DOUBLE AS x_3812, 0.0::DOUBLE AS y_3812, 0.0::DOUBLE AS lon, 0.0::DOUBLE AS lat WHERE 1=0)"
        )
        s2 = (_TT_SQL_DIR / "02_macro_and_unique_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(s2.format(hw_targets_expr=hw_e))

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
                    f"SELECT h3_res12, lon, lat FROM tmp_tt_road_magnets WHERE h3_res9 = {r9} ORDER BY h3_res12 LIMIT {max_src}"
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
        if orig_res9_expr and self.get_relation_columns(orig_res9_expr):
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_tt_sampled_parents AS "
                f"SELECT DISTINCT o9.origin_h3_cell AS parent_res9, o9.origin_anchor_h3_cell AS anchor_res12, "
                f"h3_cell_to_lng_udf(o9.origin_anchor_h3_cell) AS lon, h3_cell_to_lat_udf(o9.origin_anchor_h3_cell) AS lat, "
                f"ST_X(ST_Transform(ST_Point(h3_cell_to_lng_udf(o9.origin_anchor_h3_cell), h3_cell_to_lat_udf(o9.origin_anchor_h3_cell)), 'OGC:CRS84', 'EPSG:3812', true)) AS ax_3812, "
                f"ST_Y(ST_Transform(ST_Point(h3_cell_to_lng_udf(o9.origin_anchor_h3_cell), h3_cell_to_lat_udf(o9.origin_anchor_h3_cell)), 'OGC:CRS84', 'EPSG:3812', true)) AS ay_3812 "
                f"FROM {orig_res9_expr} o9 WHERE o9.origin_h3_cell IN ({tiles_in})"
            )
        else:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_tt_sampled_parents AS "
                f"SELECT h3_res9 AS parent_res9, FIRST(h3_res12) AS anchor_res12, FIRST(lon) AS lon, FIRST(lat) AS lat, "
                f"FIRST(x_3812) AS ax_3812, FIRST(y_3812) AS ay_3812 FROM tmp_tt_road_magnets WHERE h3_res9 IN ({tiles_in}) GROUP BY h3_res9"
            )
        macro_srcs = [(int(r[0]), float(r[2]), float(r[3])) for r in self.conn.execute("SELECT parent_res9, anchor_res12, lon, lat FROM tmp_tt_sampled_parents").fetchall()]
        macro_tgts = [(int(r[0]), float(r[1]), float(r[2])) for r in self.conn.execute(f"SELECT target_res12, lon, lat FROM tmp_tt_unique_macro_targets LIMIT {max_mac_tgt}").fetchall()]
        return local_batches, macro_srcs, macro_tgts
