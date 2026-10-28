# core/base_wide_context_processor.py
# VERSION ID: 02

from typing import Dict, List, Optional, Tuple
from core.base_processor import BaseProcessor

BUILDING_SUBTYPES: Tuple[str, ...] = (
    "residential", "commercial", "industrial", "education", "civic",
    "medical", "religious", "transportation", "entertainment"
)
ROAD_CLASSES: Tuple[str, ...] = ("primary", "secondary", "tertiary", "residential")
TRANSIT_MODES: Tuple[str, ...] = ("tram", "metro", "rail", "bus")
ORPHAN_DIAGNOSTIC_COLS: Tuple[str, ...] = (
    "has_orphan_address", "has_orphan_poi", "is_isolated_habited_bld", "has_fused_superpoi"
)


def get_target_match_sql(target: str, alias: str = "fs") -> str:
    p, s, th, ty = f"{alias}.primary_cat", f"{alias}.secondary_cat", f"{alias}.theme", f"{alias}.type"
    mapping = {
        "park": f"({th} = 'base' AND {ty} = 'land_use' AND ({p} IN ('park', 'recreation') OR {s} IN ('park', 'recreation', 'garden', 'nature_reserve')))",
        "college_university": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'college_university' OR {s} = 'college_university'))",
        "school": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school') OR {s} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school')))",
        "hospital": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'hospital' OR {s} = 'hospital'))",
        "pharmacy": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'pharmacy' OR {s} = 'pharmacy'))",
        "supermarket": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('food_and_beverage_store', 'convenience_store', 'supermarket') OR {s} IN ('supermarket', 'grocery_store', 'food_and_beverage_store', 'convenience_store')))",
        "restaurant": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe') OR {s} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe')))",
        "stop_tram": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_tram', '0', 'tram'))",
        "stop_metro": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_metro', '1', 'metro'))",
        "stop_rail": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_rail', '2', 'rail'))",
        "stop_bus": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_bus', '3', 'bus'))",
    }
    return mapping[target] if target in mapping else f"({p} = '{target}' OR {s} = '{target}')"


class BaseWideContextProcessor(BaseProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Shared OOP Base Processor for Stage 51 & Stage 52.
    Consumes pre-computed `topo_flags` and imputed building categories from Stage 18 (`super_entities_atomic`)
    with automatic fallback to raw topological calculation when Stage 18 is absent.
    """
    BUILDING_SUBTYPES = BUILDING_SUBTYPES
    ROAD_CLASSES = ROAD_CLASSES
    TRANSIT_MODES = TRANSIT_MODES
    ORPHAN_DIAGNOSTIC_COLS = ORPHAN_DIAGNOSTIC_COLS

    @staticmethod
    def bld_agg_sql(alias: str = "b") -> str:
        known_in = ", ".join(f"'{s}'" for s in BUILDING_SUBTYPES)
        sub_cols = [f"COALESCE(BOOL_OR({alias}.subtype = '{s}'), FALSE) AS has_bld_{s}" for s in BUILDING_SUBTYPES]
        sub_cols.append(
            f"COALESCE(BOOL_OR({alias}.subtype = '' OR {alias}.subtype NOT IN ({known_in})), FALSE) AS has_bld_unclassified"
        )
        return ", ".join(sub_cols)

    @staticmethod
    def topo_agg_sql(alias: str = "t") -> str:
        cols = [f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)]
        return ", ".join([f"COALESCE(BOOL_OR({alias}.{c}), FALSE) AS {c}" for c in cols])

    @staticmethod
    def trans_agg_sql() -> str:
        return ", ".join(
            [f"COALESCE(BOOL_OR(tok = 'road_{rc}'), FALSE) AS has_road_{rc}" for rc in ROAD_CLASSES]
            + [f"COALESCE(BOOL_OR(tok IN ('route_{m}', '{i}')), FALSE) AS has_route_{m}" for i, m in enumerate(TRANSIT_MODES)]
            + [f"COALESCE(BOOL_OR(tok IN ('stop_{m}', '{i}')), FALSE) AS has_stop_{m}" for i, m in enumerate(TRANSIT_MODES)]
        )

    def _resolve_co_presence_cell_expr(self, tbl: str) -> Optional[Tuple[str, str]]:
        cols = self.get_relation_columns(tbl)
        if "h3_res9" in cols:
            return "unnest(h3_res9)::BIGINT", "h3_res9 IS NOT NULL"
        if "h3_cell" in cols:
            return "h3_cell::BIGINT", "h3_cell IS NOT NULL AND h3_cell > 0"
        if "h3_res10" in cols:
            return "h3_to_parent_macro(unnest(h3_res10), 9)::BIGINT", "h3_res10 IS NOT NULL"
        return None

    def build_transport_token_unions(self, flt_tables: Dict[str, str], include_geom: bool = False) -> List[str]:
        geom_col = ", geometry" if include_geom else ""
        geom_flt = "geometry IS NOT NULL AND " if include_geom else ""
        parts: List[str] = []
        if "transportation_segment" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transportation_segment"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, 'road_' || COALESCE(CAST(misc.class AS VARCHAR), '') AS tok FROM {flt_tables['transportation_segment']} WHERE {geom_flt}h3_res10 IS NOT NULL")
        if "transit_route" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_route"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS tok FROM {flt_tables['transit_route']} WHERE {geom_flt}h3_res10 IS NOT NULL")
        if "transit_stop" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_stop"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, unnest(CASE WHEN misc.route_types IS NOT NULL AND len(misc.route_types) > 0 THEN misc.route_types ELSE [COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus')]::VARCHAR[] END) AS tok FROM {flt_tables['transit_stop']} WHERE {geom_flt}h3_res10 IS NOT NULL")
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
                    f"INSERT INTO {out_temp_table} "
                    f"SELECT entity_id::VARCHAR, "
                    f"COALESCE(topo_flags.is_face_to_primary, FALSE), COALESCE(topo_flags.is_face_to_secondary, FALSE), "
                    f"COALESCE(topo_flags.is_face_to_tertiary, FALSE), COALESCE(topo_flags.is_face_to_residential, FALSE), "
                    f"COALESCE(topo_flags.is_facing_road_with_tram, FALSE), COALESCE(topo_flags.is_facing_road_with_bus, FALSE), "
                    f"COALESCE(topo_flags.has_pass_1, FALSE), COALESCE(topo_flags.has_pass_2, FALSE), "
                    f"COALESCE(topo_flags.has_pass_3, FALSE), COALESCE(topo_flags.has_pass_4, FALSE) "
                    f"FROM {super_atomic_expr} "
                    f"WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL AND ("
                    f"best_pass IS NOT NULL OR COALESCE(topo_flags.has_pass_1, FALSE) OR COALESCE(topo_flags.has_pass_2, FALSE) "
                    f"OR COALESCE(topo_flags.has_pass_3, FALSE) OR COALESCE(topo_flags.has_pass_4, FALSE))"
                )
                return
        if not topo_store_expr:
            return
        road_cte = "SELECT ''::VARCHAR AS segment_id, 0::BIGINT AS h3_co WHERE 1=0"
        if "transportation_segment" in flt_tables:
            r_tbl = flt_tables["transportation_segment"]
            r_co = self._resolve_co_presence_cell_expr(r_tbl)
            if r_co:
                road_cte = f"SELECT {self.resolve_entity_id_expr(r_tbl)}::VARCHAR AS segment_id, {r_co[0]} AS h3_co FROM {r_tbl} WHERE {r_co[1]}"
        t_unions: List[str] = []
        for k, tv, bv in (("transit_route", "('0', 'route_tram', 'tram')", "('3', 'route_bus', 'bus')"), ("transit_stop", "('0', 'stop_tram', 'tram')", "('3', 'stop_bus', 'bus')")):
            if k in flt_tables:
                t_co = self._resolve_co_presence_cell_expr(flt_tables[k])
                if t_co:
                    t_unions.append(f"SELECT {t_co[0]} AS h3_co, CASE WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {tv} THEN 'tram' WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {bv} THEN 'bus' ELSE 'other' END AS t_mode FROM {flt_tables[k]} WHERE {t_co[1]}")
        t_cte = " UNION ALL ".join(t_unions) if t_unions else "SELECT 0::BIGINT AS h3_co, ''::VARCHAR AS t_mode WHERE 1=0"
        self.conn.execute(
            f"INSERT INTO {out_temp_table} WITH road_cells AS ({road_cte}), "
            f"qualified_segments AS (SELECT r.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus FROM road_cells r LEFT JOIN ({t_cte}) t ON r.h3_co = t.h3_co GROUP BY r.segment_id), "
            f"unnested_topo AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, unnest(facing_segments) AS seg FROM {topo_store_expr} WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0) "
            f"SELECT u.building_id, COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE), "
            f"COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE), COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE) "
            f"FROM unnested_topo u LEFT JOIN qualified_segments q ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = q.segment_id GROUP BY u.building_id"
        )