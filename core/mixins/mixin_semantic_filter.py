# core/mixins/mixin_semantic_filter.py
# VERSION ID: 03

import logging
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys

logger = logging.getLogger(__name__)


class SemanticFilterIntrospectionMixin:
    """
    [GLOBAL-ARC-15], [GLOBAL-ARC-31] & [REG-FLT-SEM-01] Shared semantic path and bi-level
    category introspection mixin for SemanticFilteringProcessor and FeatureStoreProcessor[cite: 1].
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        try:
            from core.parquet_contracts import ParquetContractValidator
            mappings = ParquetContractValidator.get_semantic_filter_mappings()
            schema_key = f"{theme}_{feature_type}"
            if schema_key in mappings and mappings[schema_key]:
                clean_path = str(mappings[schema_key]).strip()
                return clean_path if clean_path.startswith("misc.") else f"misc.{clean_path}"
        except (OSError, ValueError, KeyError) as e:
            logger.warning(f"Failed to retrieve category path from SSOT for {theme}_{feature_type}: {e}")
        return None

    def _resolve_active_category_paths(
        self,
        source_expression: str,
        theme: str,
        feature_type: str,
    ) -> List[str]:
        primary_path = self._get_category_path(theme, feature_type)
        if not primary_path:
            return []

        candidates = [primary_path]
        if primary_path == "misc.subtype":
            candidates.append("misc.class")
        elif primary_path == "misc.basic_category":
            candidates.append("misc.category")

        active_paths: List[str] = []
        for candidate in candidates:
            try:
                self.conn.execute(f"SELECT {candidate} FROM {source_expression} LIMIT 0")
                active_paths.append(candidate)
            except duckdb.BinderException:
                continue
        return active_paths

    def _resolve_semantic_expressions(
        self,
        active_conn: duckdb.DuckDBPyConnection,
        tbl: str,
        cols: List[str],
    ) -> Tuple[str, str]:
        if "misc" not in cols:
            return "'<NULL>'", "'<NULL>'"
        try:
            res_type = active_conn.execute(f"DESCRIBE SELECT misc FROM {tbl}").fetchone()
            struct_keys = set(get_top_level_struct_keys(str(res_type[1]))) if res_type else set()
        except duckdb.Error:
            struct_keys = set()

        schema_key = ""
        try:
            sample = active_conn.execute(f"SELECT theme, type FROM {tbl} LIMIT 1").fetchone()
            if sample and sample[0] and sample[1]:
                schema_key = f"{sample[0]}_{sample[1]}"
        except duckdb.Error:
            schema_key = ""
        if not schema_key:
            return "'<NULL>'", "'<NULL>'"

        cfg_dims = self.config["global.cube_theme_dimensions"]
        if not isinstance(cfg_dims, dict) or schema_key not in cfg_dims or len(cfg_dims[schema_key]) < 2:
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing or invalid dimension pair for '{schema_key}' "
                f"in 'global.cube_theme_dimensions'."
            )

        prim_key = str(cfg_dims[schema_key][0]).replace("misc.", "")
        sec_key = str(cfg_dims[schema_key][1]).replace("misc.", "")
        prim_expr = (
            f"COALESCE(CAST(misc.\"{prim_key}\" AS VARCHAR), '<NULL>')"
            if prim_key in struct_keys else "'<NULL>'"
        )

        if schema_key == "transit_stop" and "route_types" in struct_keys:
            fallback_rt = (
                "COALESCE(CAST(misc.\"route_type\" AS VARCHAR), 'stop_bus')"
                if "route_type" in struct_keys else "'stop_bus'"
            )
            sec_expr = (
                f"unnest(CASE WHEN misc.\"route_types\" IS NOT NULL AND len(misc.\"route_types\") > 0 "
                f"THEN misc.\"route_types\" ELSE [{fallback_rt}]::VARCHAR[] END)"
            )
        elif schema_key == "transit_route" and "route_type" in struct_keys:
            sec_expr = (
                "CASE CAST(misc.\"route_type\" AS VARCHAR) "
                "WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' "
                "WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' "
                "ELSE COALESCE(CAST(misc.\"route_type\" AS VARCHAR), 'route_bus') END"
            )
        elif sec_key in struct_keys:
            sec_expr = f"COALESCE(CAST(misc.\"{sec_key}\" AS VARCHAR), '<NULL>')"
        elif "class" in struct_keys:
            sec_expr = "COALESCE(CAST(misc.\"class\" AS VARCHAR), '<NULL>')"
        elif "category" in struct_keys:
            sec_expr = "COALESCE(CAST(misc.\"category\" AS VARCHAR), '<NULL>')"
        else:
            sec_expr = "'<NULL>'"

        return prim_expr, sec_expr