# core/mixins/ingest_overture_transit/mixin_ingest_safe_path.py
# VERSION ID: 02

import re
import duckdb

_NAMES_COMMON_RE = re.compile(r"element_at\(\s*names\.common\s*,\s*'[a-z]+'\s*\)\[1\]")


class IngestSafePathMixin:
    """[REG-DL-01] & [GLOBAL-ARC-31] Orthogonal safe SQL path probing and fallback resolution mixin[cite: 1]."""
    conn: duckdb.DuckDBPyConnection

    def _resolve_safe_path(
        self,
        raw_parquet_str: str,
        col_name: str,
        path: str,
        is_root: bool,
        feature_type: str,
    ) -> str:
        try:
            self.conn.execute(f"SELECT {path} FROM read_parquet('{raw_parquet_str}') LIMIT 0")
            return path
        except duckdb.BinderException:
            if _NAMES_COMMON_RE.search(path):
                fallback_no_common = _NAMES_COMMON_RE.sub("NULL::VARCHAR", path)
                try:
                    self.conn.execute(
                        f"SELECT {fallback_no_common} FROM read_parquet('{raw_parquet_str}') LIMIT 0"
                    )
                    return fallback_no_common
                except duckdb.BinderException:
                    pass
            if not is_root and col_name in ("route_type", "route_types") and path.startswith("misc."):
                lbl_prefix = "route" if feature_type == "route" else "stop"
                default_expr = (
                    f"CASE WHEN UPPER(COALESCE(misc.operator, '')) = 'SNCB' "
                    f"THEN '{lbl_prefix}_rail' ELSE '{lbl_prefix}_bus' END"
                )
                return f"[{default_expr}]::VARCHAR[]" if col_name == "route_types" else default_expr
            if not is_root and col_name == "brand":
                return "NULL::VARCHAR"
            return "FALSE" if (is_root and col_name == "has_name") else "NULL"
