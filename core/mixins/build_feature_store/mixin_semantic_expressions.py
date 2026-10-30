# core/mixins/build_feature_store/mixin_semantic_expressions.py
# VERSION ID: 01

from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys


class SemanticExpressionsMixin:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [REG-FLT-SEM-01] Resolves primary/secondary SQL expressions[cite: 1].
    """
    config: Dict[str, Any]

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
            struct_keys = (
                set(get_top_level_struct_keys(str(res_type[1]))) if res_type else set()
            )
        except duckdb.Error:
            struct_keys = set()

        schema_key = ""
        try:
            sample = active_conn.execute(
                f"SELECT theme, type FROM {tbl} LIMIT 1"
            ).fetchone()
            if sample and sample[0] and sample[1]:
                schema_key = f"{sample[0]}_{sample[1]}"
        except duckdb.Error:
            schema_key = ""
        if not schema_key:
            return "'<NULL>'", "'<NULL>'"

        cfg_dims = self.config["global.cube_theme_dimensions"]
        if (
            not isinstance(cfg_dims, dict)
            or schema_key not in cfg_dims
            or len(cfg_dims[schema_key]) < 2
        ):
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing or invalid dimension pair for '{schema_key}' "
                f"in 'global.cube_theme_dimensions'."
            )

        prim_key = str(cfg_dims[schema_key][0]).replace("misc.", "")
        sec_key = str(cfg_dims[schema_key][1]).replace("misc.", "")
        prim_expr = (
            f'COALESCE(CAST(misc."{prim_key}" AS VARCHAR), \'<NULL>\')'
            if prim_key in struct_keys
            else "'<NULL>'"
        )

        if schema_key == "transit_stop" and "route_types" in struct_keys:
            fallback_rt = (
                'COALESCE(CAST(misc."route_type" AS VARCHAR), \'stop_bus\')'
                if "route_type" in struct_keys
                else "'stop_bus'"
            )
            sec_expr = (
                f'unnest(CASE WHEN misc."route_types" IS NOT NULL AND len(misc."route_types") > 0 '
                f'THEN misc."route_types" ELSE [{fallback_rt}]::VARCHAR[] END)'
            )
        elif schema_key == "transit_route" and "route_type" in struct_keys:
            sec_expr = (
                'CASE CAST(misc."route_type" AS VARCHAR) '
                "WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' "
                "WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' "
                'ELSE COALESCE(CAST(misc."route_type" AS VARCHAR), \'route_bus\') END'
            )
        elif sec_key in struct_keys:
            sec_expr = f'COALESCE(CAST(misc."{sec_key}" AS VARCHAR), \'<NULL>\')'
        elif "class" in struct_keys:
            sec_expr = 'COALESCE(CAST(misc."class" AS VARCHAR), \'<NULL>\')'
        elif "category" in struct_keys:
            sec_expr = 'COALESCE(CAST(misc."category" AS VARCHAR), \'<NULL>\')'
        else:
            sec_expr = "'<NULL>'"

        return prim_expr, sec_expr