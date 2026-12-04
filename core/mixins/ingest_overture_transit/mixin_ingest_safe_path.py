# core/mixins/ingest_overture_transit/mixin_ingest_safe_path.py

import re
from typing import Any, Dict, List
import duckdb

_NAMES_COMMON_RE = re.compile(r"element_at\(\s*names\.common\s*,\s*'[a-z]+'\s*\)\[1\]")


class IngestSafePathMixin:
    """[REG-DL-01] & [GLOBAL-ARC-31] Orthogonal safe SQL path probing and CSV-driven fallback resolution mixin."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _resolve_safe_path(
        self: Any,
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
                lbl_col = "default_route_label" if feature_type == "route" else "default_stop_label"
                gtfs_sources = self.load_cfg_csv_to_temp_table(
                    "ingest_overture_transit.gtfs_sources_cfg_csv", "tmp_cfg_gtfs_sources_00"
                )
                cases: List[str] = [
                    f"WHEN UPPER(COALESCE(misc.operator, '')) = UPPER('{r['operator_name']}') THEN '{r[lbl_col]}'"
                    for r in gtfs_sources.values()
                    if str(r["enabled"]).strip().lower() == "true"
                ]
                fallback_lbl = "route_bus" if feature_type == "route" else "stop_bus"
                default_expr = f"CASE {' '.join(cases)} ELSE '{fallback_lbl}' END" if cases else f"'{fallback_lbl}'"
                return f"[{default_expr}]::VARCHAR[]" if col_name == "route_types" else default_expr
            if not is_root and col_name == "brand":
                return "NULL::VARCHAR"
            return "FALSE" if (is_root and col_name == "has_name") else "NULL"
