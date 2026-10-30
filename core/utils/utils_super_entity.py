# core/utils/utils_super_entity.py
# VERSION ID: 05

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor

ROLE_MAP: Dict[str, str] = {
    "buildings_building": "BUILDING",
    "base_land_use": "LAND_USE",
    "addresses_address": "ADDRESS",
    "places_place": "POI",
    "transit_stop": "TRANSIT_STOP",
    "base_water": "WATER",
    "transportation_segment": "ROAD_SEGMENT",
    "transit_route": "TRANSIT_ROUTE",
}


def register_lexical_macros(conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]) -> str:
    """[REG-SUPER-01] Registers the bilingual FR/NL lexical normalization macro in DuckDB."""
    prefixes = [str(p).strip().lower() for p in config["build_super_entity_store.street_prefixes_fr_nl"] if str(p).strip()]
    suffixes = [str(s).strip().lower() for s in config["build_super_entity_store.street_suffixes_nl"] if str(s).strip()]
    pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
    suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
    conn.execute(f"""
        CREATE OR REPLACE MACRO norm_lex(s) AS (
            TRIM(regexp_replace(regexp_replace(regexp_replace(regexp_replace(
                strip_accents(LOWER(COALESCE(s, ''))),
                '\\b(de|du|des|la|le|les|l|d|van|den|der|het|ter|ten)\\b', ' ', 'g'
            ), '[^a-z0-9]+', ' ', 'g'), '{pref_re}', ''), '{suff_re}', ''))
        );
    """)
    fusion_domains = config["build_super_entity_store.semantic_fusion_domains"]
    cases = [
        f"WHEN p_cat IN ({', '.join(repr(str(c)) for c in cats)}) OR s_cat IN ({', '.join(repr(str(c)) for c in cats)}) THEN '{dom}'"
        for dom, cats in fusion_domains.items() if isinstance(cats, list) and cats
    ]
    return f"CASE {' '.join(cases)} ELSE 'GENERAL' END" if cases else "'GENERAL'"


def resolve_co_presence_cell_expr(proc: BaseProcessor, tbl: str) -> Optional[Tuple[str, str]]:
    cols = proc.get_relation_columns(tbl)
    if "h3_res9" in cols:
        return "unnest(h3_res9)::BIGINT", "h3_res9 IS NOT NULL"
    if "h3_cell" in cols:
        return "h3_cell::BIGINT", "h3_cell IS NOT NULL AND h3_cell > 0"
    if "h3_res10" in cols:
        return "h3_to_parent_macro(unnest(h3_res10), 9)::BIGINT", "h3_res10 IS NOT NULL"
    return None


def build_road_transit_co_presence_sql(proc: BaseProcessor, flt_tables: Dict[str, str]) -> Tuple[str, str]:
    road_cell_cte = "SELECT ''::VARCHAR AS segment_id, 0::BIGINT AS h3_co WHERE 1=0"
    if "transportation_segment" in flt_tables:
        r_tbl = flt_tables["transportation_segment"]
        r_co = resolve_co_presence_cell_expr(proc, r_tbl)
        if r_co:
            road_cell_cte = f"SELECT {proc.resolve_entity_id_expr(r_tbl)}::VARCHAR AS segment_id, {r_co[0]} AS h3_co FROM {r_tbl} WHERE {r_co[1]}"

    t_unions: List[str] = []
    for k, tv, bv in (("transit_route", "('0', 'route_tram', 'tram')", "('3', 'route_bus', 'bus')"), ("transit_stop", "('0', 'stop_tram', 'tram')", "('3', 'stop_bus', 'bus')")):
        if k in flt_tables:
            t_co = resolve_co_presence_cell_expr(proc, flt_tables[k])
            if t_co:
                t_unions.append(
                    f"SELECT {t_co[0]} AS h3_co, CASE WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {tv} THEN 'tram' "
                    f"WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {bv} THEN 'bus' ELSE 'other' END AS t_mode FROM {flt_tables[k]} WHERE {t_co[1]}"
                )
    return road_cell_cte, (" UNION ALL ".join(t_unions) if t_unions else "SELECT 0::BIGINT AS h3_co, ''::VARCHAR AS t_mode WHERE 1=0")


def build_div_and_topo_lookups(
    proc: BaseProcessor, div_bridge_expr: Optional[str], topo_store_expr: Optional[str], flt_tables: Dict[str, str]
) -> None:
    conn = proc.conn
    conn.execute(Path("core/sql/build_super_entity_store_lookups.sql").read_text(encoding="utf-8"))
    if div_bridge_expr and proc.get_relation_columns(div_bridge_expr):
        conn.execute(f"""
            INSERT INTO tmp_div_lookup
            SELECT h3_cell::BIGINT, {{
                'country': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1),
                'region_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
                'region_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
                'admin_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
                'admin_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
                'locality_fr': COALESCE(
                    FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 4),
                    FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
                    FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
                    FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1)
                ),
                'locality_nl': COALESCE(
                    FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 4),
                    FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 3),
                    FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 2),
                    FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 1)
                ),
                'neighborhood_fr': FIRST(COALESCE(name_fr, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 5),
                'neighborhood_nl': FIRST(COALESCE(name_nl, name) ORDER BY division_id) FILTER (WHERE hierarchy_level = 5)
            }} FROM {div_bridge_expr} WHERE h3_cell IS NOT NULL GROUP BY h3_cell
        """)
    if not topo_store_expr or not proc.get_relation_columns(topo_store_expr):
        return

    road_expr = flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else None
    road_name_cte = "SELECT ''::VARCHAR AS segment_id, ''::VARCHAR AS r_fr, ''::VARCHAR AS r_nl WHERE 1=0"
    if road_expr and proc.get_relation_columns(road_expr):
        r_res = conn.execute(f"DESCRIBE SELECT misc FROM {road_expr}").fetchone()
        r_keys = set(get_top_level_struct_keys(str(r_res[1]))) if r_res else set()
        n_fr = "COALESCE(misc.name_fr, misc.name)" if "name_fr" in r_keys else ("misc.name" if "name" in r_keys else "NULL")
        n_nl = "COALESCE(misc.name_nl, misc.name)" if "name_nl" in r_keys else ("misc.name" if "name" in r_keys else "NULL")
        road_name_cte = f"SELECT {proc.resolve_entity_id_expr(road_expr)}::VARCHAR AS segment_id, FIRST(norm_lex({n_fr})) AS r_fr, FIRST(norm_lex({n_nl})) AS r_nl FROM {road_expr} GROUP BY 1"

    road_cell_cte, t_cte = build_road_transit_co_presence_sql(proc, flt_tables)
    seg_order = (
        "CASE WHEN u.seg.class IN ('service', 'footway') THEN 1 ELSE 0 END ASC, "
        "u.seg.distance_pass ASC, "
        "CASE u.seg.class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3 "
        "WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 "
        "WHEN 'pedestrian' THEN 7 WHEN 'unclassified' THEN 8 WHEN 'service' THEN 9 ELSE 10 END ASC, "
        "u.seg.segment_id ASC"
    )
    conn.execute(f"""
        INSERT INTO tmp_topo_lookup
        WITH road_names AS ({road_name_cte}), road_cells AS ({road_cell_cte}),
        qualified_segments AS (SELECT rc.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus FROM road_cells rc LEFT JOIN ({t_cte}) t ON rc.h3_co = t.h3_co GROUP BY rc.segment_id),
        un_topo AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, unnest(facing_segments) AS seg FROM {topo_store_expr} WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0)
        SELECT u.building_id, FIRST(u.seg.distance_pass ORDER BY {seg_order})::INTEGER,
               FIRST(regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') ORDER BY {seg_order}),
               list_distinct(list(regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') ORDER BY {seg_order})),
               list(STRUCT_PACK(segment_id := regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', ''), class := COALESCE(u.seg.class, ''), distance_pass := u.seg.distance_pass::INTEGER, r_fr := COALESCE(r.r_fr, ''), r_nl := COALESCE(r.r_nl, '')) ORDER BY {seg_order}),
               list_distinct(list_filter(list(r.r_fr), lambda x: x IS NOT NULL AND x != '')),
               list_distinct(list_filter(list(r.r_nl), lambda x: x IS NOT NULL AND x != '')),
               STRUCT_PACK(is_face_to_primary := COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE), is_face_to_secondary := COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE), is_face_to_tertiary := COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE), is_face_to_residential := COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE), is_facing_road_with_tram := COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE), is_facing_road_with_bus := COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE), has_pass_1 := COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE), has_pass_2 := COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE), has_pass_3 := COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE), has_pass_4 := COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE))
        FROM un_topo u LEFT JOIN road_names r ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = r.segment_id
        LEFT JOIN qualified_segments q ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = q.segment_id GROUP BY u.building_id;
        INSERT INTO tmp_road_has_bld SELECT DISTINCT unnest(facing_segment_ids) FROM tmp_topo_lookup WHERE facing_segment_ids IS NOT NULL AND len(facing_segment_ids) > 0;
    """)