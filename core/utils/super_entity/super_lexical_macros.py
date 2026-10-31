# core/utils/super_entity/super_lexical_macros.py
# VERSION ID: 01

from typing import Any, Dict, Optional, Tuple
import duckdb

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
    """[REG-SUPER-01] Registers the bilingual FR/NL lexical normalization macro in DuckDB[cite: 1]."""
    prefixes = [
        str(p).strip().lower()
        for p in config["build_super_entity_store.street_prefixes_fr_nl"]
        if str(p).strip()
    ]
    suffixes = [
        str(s).strip().lower()
        for s in config["build_super_entity_store.street_suffixes_nl"]
        if str(s).strip()
    ]
    pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
    suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
    macro_sql = (
        f"CREATE OR REPLACE MACRO norm_lex(s) AS ("
        f"TRIM(regexp_replace(regexp_replace(regexp_replace(regexp_replace("
        f"strip_accents(LOWER(COALESCE(s, ''))), "
        f"'\\b(de|du|des|la|le|les|l|d|van|den|der|het|ter|ten)\\b', ' ', 'g'), "
        f"'[^a-z0-9]+', ' ', 'g'), '{pref_re}', ''), '{suff_re}', '')));"
    )
    conn.execute(macro_sql)
    fusion_domains = config["build_super_entity_store.semantic_fusion_domains"]
    cases = [
        f"WHEN p_cat IN ({', '.join(repr(str(c)) for c in cats)}) OR s_cat IN ({', '.join(repr(str(c)) for c in cats)}) THEN '{dom}'"
        for dom, cats in fusion_domains.items()
        if isinstance(cats, list) and cats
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