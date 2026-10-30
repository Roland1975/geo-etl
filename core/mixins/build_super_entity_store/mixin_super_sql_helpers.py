# core/mixins/build_super_entity_store/mixin_super_sql_helpers.py
# VERSION ID: 02

from typing import Set


class SuperEntitySqlHelpersMixin:
    """[REG-SUPER-01] & [GLOBAL-ARC-31] Bilingual FR/NL SQL projection helper mixin."""

    @staticmethod
    def _split_lang_sql(expr: str, part: int) -> str:
        return (
            f"CASE WHEN strpos(COALESCE({expr}, ''), ' - ') > 0 "
            f"THEN TRIM(split_part({expr}, ' - ', {part})) ELSE {expr} END"
        )

    @staticmethod
    def _first_misc_str(col: str, s_keys: Set[str], default: str = "NULL::VARCHAR") -> str:
        return (
            f'NULLIF(TRIM(FIRST(CAST(misc."{col}" AS VARCHAR))), \'\')'
            if col in s_keys
            else default
        )