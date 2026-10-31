# core/utils/super_entity/super_topo_lookups.py
# VERSION ID: 01

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.utils.super_entity.super_lexical_macros import resolve_co_presence_cell_expr

_SUPER_SQL_DIR = Path("core/sql/super_entity")


def build_road_transit_co_presence_sql(
    proc: BaseProcessor, flt_tables: Dict[str, str]
) -> Tuple[str, str]:
    road_cell_cte = "SELECT ''::VARCHAR AS segment_id, 0::BIGINT AS h3_co WHERE 1=0"
    if "transportation_segment" in flt_tables:
        r_tbl = flt_tables["transportation_segment"]
        r_co = resolve_co_presence_cell_expr(proc, r_tbl)
        if r_co:
            road_cell_cte = (
                f"SELECT {proc.resolve_entity_id_expr(r_tbl)}::VARCHAR AS segment_id, "
                f"{r_co[0]} AS h3_co FROM {r_tbl} WHERE {r_co[1]}"
            )

    t_unions: List[str] = []
    for k, tv, bv in (
        ("transit_route", "('0', 'route_tram', 'tram')", "('3', 'route_bus', 'bus')"),
        ("transit_stop", "('0', 'stop_tram', 'tram')", "('3', 'stop_bus', 'bus')"),
    ):
        if k in flt_tables:
            t_co = resolve_co_presence_cell_expr(proc, flt_tables[k])
            if t_co:
                t_unions.append(
                    f"SELECT {t_co[0]} AS h3_co, CASE WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {tv} THEN 'tram' "
                    f"WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {bv} THEN 'bus' ELSE 'other' END AS t_mode FROM {flt_tables[k]} WHERE {t_co[1]}"
                )
    return road_cell_cte, (
        " UNION ALL ".join(t_unions)
        if t_unions
        else "SELECT 0::BIGINT AS h3_co, ''::VARCHAR AS t_mode WHERE 1=0"
    )


def build_div_and_topo_lookups(
    proc: BaseProcessor,
    div_bridge_expr: Optional[str],
    topo_store_expr: Optional[str],
    flt_tables: Dict[str, str],
) -> None:
    conn = proc.conn
    conn.execute((_SUPER_SQL_DIR / "01_lookups_init.sql").read_text(encoding="utf-8"))
    if div_bridge_expr and proc.get_relation_columns(div_bridge_expr):
        div_sql = (_SUPER_SQL_DIR / "02_div_lookup_insert.sql").read_text(encoding="utf-8")
        conn.execute(div_sql.format(div_bridge_expr=div_bridge_expr))
    if not topo_store_expr or not proc.get_relation_columns(topo_store_expr):
        return

    road_expr = flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else None
    road_name_cte = "SELECT ''::VARCHAR AS segment_id, ''::VARCHAR AS r_fr, ''::VARCHAR AS r_nl WHERE 1=0"
    if road_expr and proc.get_relation_columns(road_expr):
        r_res = conn.execute(f"DESCRIBE SELECT misc FROM {road_expr}").fetchone()
        r_keys = set(get_top_level_struct_keys(str(r_res[1]))) if r_res else set()
        n_fr = "COALESCE(misc.name_fr, misc.name)" if "name_fr" in r_keys else ("misc.name" if "name" in r_keys else "NULL")
        n_nl = "COALESCE(misc.name_nl, misc.name)" if "name_nl" in r_keys else ("misc.name" if "name" in r_keys else "NULL")
        road_name_cte = (
            f"SELECT {proc.resolve_entity_id_expr(road_expr)}::VARCHAR AS segment_id, "
            f"FIRST(norm_lex({n_fr})) AS r_fr, FIRST(norm_lex({n_nl})) AS r_nl FROM {road_expr} GROUP BY 1"
        )

    road_cell_cte, t_cte = build_road_transit_co_presence_sql(proc, flt_tables)
    seg_order = (
        "CASE WHEN u.seg.class IN ('service', 'footway') THEN 1 ELSE 0 END ASC, "
        "u.seg.distance_pass ASC, "
        "CASE u.seg.class WHEN 'primary' THEN 1 WHEN 'trunk' THEN 2 WHEN 'secondary' THEN 3 "
        "WHEN 'tertiary' THEN 4 WHEN 'residential' THEN 5 WHEN 'living_street' THEN 6 "
        "WHEN 'pedestrian' THEN 7 WHEN 'unclassified' THEN 8 WHEN 'service' THEN 9 ELSE 10 END ASC, "
        "u.seg.segment_id ASC"
    )
    topo_sql = (_SUPER_SQL_DIR / "03_topo_lookup_insert.sql").read_text(encoding="utf-8")
    conn.execute(
        topo_sql.format(
            road_name_cte=road_name_cte,
            road_cell_cte=road_cell_cte,
            t_cte=t_cte,
            topo_store_expr=topo_store_expr,
            seg_order=seg_order,
        )
    )