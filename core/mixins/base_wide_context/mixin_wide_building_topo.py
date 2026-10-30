# core/mixins/base_wide_context/mixin_wide_building_topo.py
# VERSION ID: 01

from typing import Dict, Optional

from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.utils_super_entity import build_road_transit_co_presence_sql


class WideBuildingTopologyMixin(SchemaIntrospectionMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Building-to-road/transit topological lookup builder[cite: 1]."""

    def build_building_topology_lookup(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        out_temp_table: str = "tmp_bld_topo_lookup",
        super_atomic_expr: Optional[str] = None,
    ) -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_temp_table} ("
            f"building_id VARCHAR, is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN, "
            f"is_face_to_tertiary BOOLEAN, is_face_to_residential BOOLEAN, "
            f"is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN, "
            f"has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN)"
        )
        if super_atomic_expr and "topo_flags" in self.get_relation_columns(super_atomic_expr):
            cnt_row = self.conn.execute(
                f"SELECT COUNT(*) FROM {super_atomic_expr} "
                f"WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL"
            ).fetchone()
            if cnt_row and int(cnt_row[0]) > 0:
                self.conn.execute(
                    f"INSERT INTO {out_temp_table} SELECT entity_id::VARCHAR, "
                    f"COALESCE(topo_flags.is_face_to_primary, FALSE), "
                    f"COALESCE(topo_flags.is_face_to_secondary, FALSE), "
                    f"COALESCE(topo_flags.is_face_to_tertiary, FALSE), "
                    f"COALESCE(topo_flags.is_face_to_residential, FALSE), "
                    f"COALESCE(topo_flags.is_facing_road_with_tram, FALSE), "
                    f"COALESCE(topo_flags.is_facing_road_with_bus, FALSE), "
                    f"COALESCE(topo_flags.has_pass_1, FALSE), COALESCE(topo_flags.has_pass_2, FALSE), "
                    f"COALESCE(topo_flags.has_pass_3, FALSE), COALESCE(topo_flags.has_pass_4, FALSE) "
                    f"FROM {super_atomic_expr} WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL AND ("
                    f"best_pass IS NOT NULL OR COALESCE(topo_flags.has_pass_1, FALSE) "
                    f"OR COALESCE(topo_flags.has_pass_2, FALSE) OR COALESCE(topo_flags.has_pass_3, FALSE) "
                    f"OR COALESCE(topo_flags.has_pass_4, FALSE))"
                )
                return
        if not topo_store_expr:
            return
        road_cte, t_cte = build_road_transit_co_presence_sql(self, flt_tables)  # type: ignore[arg-type]
        self.conn.execute(
            f"INSERT INTO {out_temp_table} WITH road_cells AS ({road_cte}), "
            f"qualified_segments AS (SELECT r.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, "
            f"COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus FROM road_cells r "
            f"LEFT JOIN ({t_cte}) t ON r.h3_co = t.h3_co GROUP BY r.segment_id), "
            f"unnested_topo AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, "
            f"unnest(facing_segments) AS seg FROM {topo_store_expr} "
            f"WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0) "
            f"SELECT u.building_id, COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE), "
            f"COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE), "
            f"COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE), "
            f"COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE), "
            f"COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE), "
            f"COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE), "
            f"COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE) "
            f"FROM unnested_topo u LEFT JOIN qualified_segments q "
            f"ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = q.segment_id GROUP BY u.building_id"
        )