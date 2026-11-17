# core/mixins/base_processor/mixin_relation_introspection.py
# VERSION ID: 04

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb


class RelationIntrospectionMixin:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [REG-GEO-04] DuckDB relation column introspection,
    canonical entity_id resolution, and Time Capsule *_cfg.csv loader into DuckDB TEMP TABLE.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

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
        [REG-GEO-04] Resolves canonical parent entity_id expression on clipped or raw tables,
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

    def load_cfg_csv_to_temp_table(
        self, cfg_key: str, table_name: str
    ) -> Dict[str, Dict[str, str]]:
        """
        [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Reads self.config[cfg_key], creates a DuckDB TEMP TABLE
        via read_csv_auto(comment='#', header=true, all_varchar=true), and returns a dict keyed by col 0.
        """
        raw_path = str(self.config[cfg_key]).strip()
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if fallback_path.exists():
                csv_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] CSV configuration file missing for '{cfg_key}': '{csv_path.as_posix()}'."
                )

        csv_posix = csv_path.as_posix()
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {table_name} AS "
            f"SELECT * FROM read_csv_auto('{csv_posix}', comment='#', header=true, all_varchar=true)"
        )
        cur = self.conn.execute(f"SELECT * FROM {table_name}")
        col_names = [str(desc[0]) for desc in (cur.description or [])]
        records = cur.fetchall()
        if not col_names:
            return {}

        out: Dict[str, Dict[str, str]] = {}
        for row in records:
            row_dict = {
                col_names[i]: (str(row[i]).strip() if row[i] is not None else "")
                for i in range(len(col_names))
            }
            pk = row_dict[col_names[0]]
            if pk:
                out[pk] = row_dict
        return out
