# core/mixins/base_processor/mixin_relation_introspection.py
# VERSION ID: 02

from typing import List, Optional
import duckdb


class RelationIntrospectionMixin:
    """
    [GLOBAL-ARC-31] & [REG-GEO-02] DuckDB relation column introspection and canonical entity_id resolution.
    """
    conn: duckdb.DuckDBPyConnection

    def get_relation_columns(
        self,
        expr: str,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> List[str]:
        active_conn = target_conn if target_conn is not None else self.conn
        try:
            rows = active_conn.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()
            return [str(r[0]) for r in rows]
        except duckdb.Error:
            return []

    def resolve_entity_id_expr(
        self,
        expr: str,
        cols: Optional[List[str]] = None,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> str:
        """
        [REG-GEO-02] Resolves canonical parent entity_id expression on clipped or raw tables,
        stripping any physical 15-hex-char H3 fragment suffix (<uuid>_<h3_hex15>_<idx>).
        """
        resolved_cols = (
            cols
            if cols is not None
            else self.get_relation_columns(expr, target_conn=target_conn)
        )
        base_expr = (
            "COALESCE(NULLIF(entity_id, id), id)"
            if "entity_id" in resolved_cols
            else "id"
        )
        return f"regexp_replace({base_expr}::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '')"