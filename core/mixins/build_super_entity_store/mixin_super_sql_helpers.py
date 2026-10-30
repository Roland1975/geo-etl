# core/mixins/build_super_entity_store/mixin_super_sql_helpers.py
# VERSION ID: 01

from typing import Set


def _split_lang_sql(expr: str, part: int) -> str:
    """[REG-SUPER-01] Splits bilingual ' - ' labels by language index (1=FR, 2=NL)[cite: 1]."""
    return f"CASE WHEN strpos(COALESCE({expr}, ''), ' - ') > 0 THEN TRIM(split_part({expr}, ' - ', {part})) ELSE {expr} END"


def _first_misc_str(col: str, s_keys: Set[str], default: str = "NULL::VARCHAR") -> str:
    """[REG-SUPER-01] Safely extracts FIRST(CAST(misc.<col> AS VARCHAR)) when present in struct[cite: 1]."""
    return (
        f'NULLIF(TRIM(FIRST(CAST(misc."{col}" AS VARCHAR))), \'\')'
        if col in s_keys
        else default
    )