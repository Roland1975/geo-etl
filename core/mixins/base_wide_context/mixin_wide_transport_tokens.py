# core/mixins/base_wide_context/mixin_wide_transport_tokens.py
# VERSION ID: 02

from typing import Dict, List, Optional

from core.mixins.base_processor import SchemaIntrospectionMixin


class WideTransportTokensMixin(SchemaIntrospectionMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Transport token unions & SuperEntity building lookup."""

    def build_transport_token_unions(
        self, flt_tables: Dict[str, str], include_geom: bool = False
    ) -> List[str]:
        geom_col = ", geometry" if include_geom else ""
        geom_flt = "geometry IS NOT NULL AND " if include_geom else ""
        parts: List[str] = []
        if "transportation_segment" in flt_tables and "h3_res10" in self.get_relation_columns(
            flt_tables["transportation_segment"]
        ):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"'road_' || COALESCE(CAST(misc.class AS VARCHAR), '') AS tok "
                f"FROM {flt_tables['transportation_segment']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        if "transit_route" in flt_tables and "h3_res10" in self.get_relation_columns(
            flt_tables["transit_route"]
        ):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') "
                f"WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' "
                f"WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' "
                f"ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS tok "
                f"FROM {flt_tables['transit_route']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        if "transit_stop" in flt_tables and "h3_res10" in self.get_relation_columns(
            flt_tables["transit_stop"]
        ):
            parts.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, "
                f"unnest(CASE WHEN misc.route_types IS NOT NULL AND len(misc.route_types) > 0 "
                f"THEN misc.route_types ELSE [COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus')]::VARCHAR[] END) AS tok "
                f"FROM {flt_tables['transit_stop']} WHERE {geom_flt}h3_res10 IS NOT NULL"
            )
        return parts

    def build_super_building_lookup(
        self,
        super_atomic_expr: Optional[str],
        out_temp_table: str = "tmp_super_bld_cat",
    ) -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_temp_table} ("
            f"building_id VARCHAR, imputed_cat VARCHAR, best_pass INTEGER, topo_match_status VARCHAR)"
        )
        if not super_atomic_expr or "entity_role" not in self.get_relation_columns(super_atomic_expr):
            return
        self.conn.execute(
            f"INSERT INTO {out_temp_table} "
            f"SELECT entity_id::VARCHAR, COALESCE(NULLIF(TRIM(primary_cat), ''), 'unclassified'), best_pass, "
            f"COALESCE(NULLIF(TRIM(topo_match_status), ''), "
            f"CASE WHEN best_pass IS NULL AND best_segment_id IS NULL THEN 'ISOLATED_UNMATCHED' ELSE 'ADEQUATE_DIRECT' END) "
            f"FROM {super_atomic_expr} WHERE entity_role = 'BUILDING'"
        )