# core/mixins/mixin_wide_lookups.py
# VERSION ID: 02

from typing import Dict, List, Optional

from core.mixins.mixin_introspection import SchemaIntrospectionMixin
from core.utils.utils_super_entity import build_road_transit_co_presence_sql


class WideTopologyLookupMixin(SchemaIntrospectionMixin):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Shared lookup builder mixin for Stage 51 & Stage 52.
    """

    def build_transport_token_unions(self, flt_tables: Dict[str, str], include_geom: bool = False) -> List[str]:
        geom_col = ", geometry" if include_geom else ""
        geom_flt = "geometry IS NOT NULL AND " if include_geom else ""
        parts: List[str] = []
        if "transportation_segment" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transportation_segment"]):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"'road_' || COALESCE(CAST(misc.class AS VARCHAR), '') AS tok "
                f"FROM {flt_tables['transportation_segment']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        if "transit_route" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_route"]):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' "
                f"WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS tok "
                f"FROM {flt_tables['transit_route']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        if "transit_stop" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_stop"]):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"unnest(CASE WHEN misc.route_types IS NOT NULL AND len(misc.route_types) > 0 THEN misc.route_types "
                f"ELSE [COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus')]::VARCHAR[] END) AS tok "
                f"FROM {flt_tables['transit_stop']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        return parts

    def build_super_building_lookup(self, super_atomic_expr: Optional[str], out_temp_table: str = "tmp_super_bld_cat") -> None:
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE {out_temp_table} (building_id VARCHAR, imputed_cat VARCHAR, best_pass INTEGER)")
        if not super_atomic_expr or "entity_role" not in self.get_relation_columns(super_atomic_expr):
            return
        self.conn.execute(
            f"INSERT INTO {out_temp_table} SELECT entity_id::VARCHAR, COALESCE(NULLIF(TRIM(primary_cat), ''), 'unclassified'), best_pass "
            f"FROM {super_atomic_expr} WHERE entity_role = 'BUILDING'"
        )

    def build_building_topology_lookup(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        out_temp_table: str = "tmp_bld_topo_lookup",
        super_atomic_expr: Optional[str] = None
    ) -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_temp_table} (building_id VARCHAR, is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN, "
            f"is_face_to_tertiary BOOLEAN, is_face_to_residential BOOLEAN, is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN, "
            f"has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN)"
        )
        if super_atomic_expr and "topo_flags" in self.get_relation_columns(super_atomic_expr):
            cnt_row = self.conn.execute(
                f"SELECT COUNT(*) FROM {super_atomic_expr} WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL"
            ).fetchone()
            if cnt_row and int(cnt_row[0]) > 0:
                self.conn.execute(
                    f"INSERT INTO {out_temp_table} SELECT entity_id::VARCHAR, "
                    f"COALESCE(topo_flags.is_face_to_primary, FALSE), COALESCE(topo_flags.is_face_to_secondary, FALSE), "
                    f"COALESCE(topo_flags.is_face_to_tertiary, FALSE), COALESCE(topo_flags.is_face_to_residential, FALSE), "
                    f"COALESCE(topo_flags.is_facing_road_with_tram, FALSE), COALESCE(topo_flags.is_facing_road_with_bus, FALSE), "
                    f"COALESCE(topo_flags.has_pass_1, FALSE), COALESCE(topo_flags.has_pass_2, FALSE), "
                    f"COALESCE(topo_flags.has_pass_3, FALSE), COALESCE(topo_flags.has_pass_4, FALSE) "
                    f"FROM {super_atomic_expr} WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL AND ("
                    f"best_pass IS NOT NULL OR COALESCE(topo_flags.has_pass_1, FALSE) OR COALESCE(topo_flags.has_pass_2, FALSE) "
                    f"OR COALESCE(topo_flags.has_pass_3, FALSE) OR COALESCE(topo_flags.has_pass_4, FALSE))"
                )
                return
        if not topo_store_expr:
            return
        road_cte, t_cte = build_road_transit_co_presence_sql(self, flt_tables)  # type: ignore[arg-type]
        self.conn.execute(
            f"INSERT INTO {out_temp_table} WITH road_cells AS ({road_cte}), "
            f"qualified_segments AS (SELECT r.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus FROM road_cells r LEFT JOIN ({t_cte}) t ON r.h3_co = t.h3_co GROUP BY r.segment_id), "
            f"unnested_topo AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, unnest(facing_segments) AS seg FROM {topo_store_expr} WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0) "
            f"SELECT u.building_id, COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE), "
            f"COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE), COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE) "
            f"FROM unnested_topo u LEFT JOIN qualified_segments q ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = q.segment_id GROUP BY u.building_id"
        )