# core/mixins/mixin_introspection.py
# VERSION ID: 01

from typing import Dict, List, Optional
import duckdb


class SchemaIntrospectionMixin:
    """
    [GLOBAL-ARC-14] & [GLOBAL-ARC-31] DuckDB relation introspection, canonical parent entity_id
    resolution, and 0-row SSOT contract relation creation mixin.
    """
    conn: duckdb.DuckDBPyConnection

    def get_relation_columns(
        self,
        expr: str,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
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
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> str:
        """
        [REG-GEO-02] Resolves canonical parent entity_id expression on clipped or raw tables,
        stripping any physical H3 fragment suffix (<uuid>_<h3_hex>_<idx>).
        """
        resolved_cols = cols if cols is not None else self.get_relation_columns(expr, target_conn=target_conn)
        base_expr = "COALESCE(NULLIF(entity_id, id), id)" if "entity_id" in resolved_cols else "id"
        return f"regexp_replace({base_expr}::VARCHAR, '_[0-9a-f]+_[0-9]+$', '')"

    def create_empty_contract_relation(
        self,
        output_name: str,
        contract: Dict[str, str],
        is_view: bool = True,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> None:
        """
        [GLOBAL-ARC-14] & [GLOBAL-ARC-37] Creates a 0-row VIEW or TABLE strictly typed to the SSOT contract.
        """
        active_conn = target_conn if target_conn is not None else self.conn
        empty_cols = [
            f"NULL::GEOMETRY('EPSG:3812') AS {col}" if dtype == "GEOMETRY('EPSG:3812')"
            else (
                f"NULL::GEOMETRY AS {col}" if "GEOMETRY" in dtype
                else (
                    f"MAP([], [])::{dtype} AS {col}" if dtype.startswith("MAP")
                    else (f"[]::{dtype} AS {col}" if dtype.endswith("[]") else f"NULL::{dtype} AS {col}")
                )
            )
            for col, dtype in contract.items()
        ]
        rel_kw = "VIEW" if is_view else "TABLE"
        active_conn.execute(f"CREATE {rel_kw} {output_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")