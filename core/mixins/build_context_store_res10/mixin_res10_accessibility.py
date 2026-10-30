# core/mixins/build_context_store_res10/mixin_res10_accessibility.py
# VERSION ID: 01

from typing import Any, Callable, Dict, List, Optional, Tuple
import duckdb


class Res10AccessibilityMixin:
    """[REG-WIDE-01] & [GLOBAL-ARC-31] Builds accessibility_flags MAP(VARCHAR, BOOLEAN) joins for Res 10[cite: 1]."""
    conn: duckdb.DuckDBPyConnection

    def _build_res10_accessibility_joins(
        self,
        fs_res9_expr: Optional[str],
        polyfill_exprs: Dict[Tuple[str, int], str],
        targets: List[str],
        profiles: List[Dict[str, Any]],
        active_res: int,
        target_sql_fn: Callable[[str, str], str],
    ) -> Tuple[List[str], str]:
        acc_cols, acc_joins, map_keys, map_vals = [], [], [], []
        if fs_res9_expr:
            target_cases = ", ".join(
                f"BOOL_OR({target_sql_fn(t, 'fs')}) AS tgt_{t}" for t in targets
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_fs_targets AS "
                f"SELECT fs.h3_index, {target_cases} FROM {fs_res9_expr} fs GROUP BY fs.h3_index"
            )
        for idx, p in enumerate(profiles):
            mode, contour = str(p["mode"]), int(p["contour"])
            orig_res = int(p["origin_res"]) if "origin_res" in p else active_res
            orig_res = orig_res if orig_res in (8, 9, 10) else 9
            tbl_alias = f"acc_{idx}"
            has_poly = bool(fs_res9_expr and (mode, contour) in polyfill_exprs)
            if has_poly:
                t_aggs = ", ".join(
                    f"COALESCE(BOOL_OR(ft.tgt_{t}), FALSE) AS is_{t}_{contour}_{mode}"
                    for t in targets
                )
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_prof_{idx} AS SELECT p.origin_h3_cell, {t_aggs} "
                    f"FROM {polyfill_exprs[(mode, contour)]} p "
                    f"JOIN tmp_fs_targets ft ON p.isochrone_h3_cell = ft.h3_index GROUP BY p.origin_h3_cell"
                )
                acc_joins.append(
                    f"LEFT JOIN tmp_prof_{idx} {tbl_alias} ON {tbl_alias}.origin_h3_cell = c.h3_res{orig_res}"
                )
            for t in targets:
                col = f"is_{t}_{contour}_{mode}"
                if col not in acc_cols:
                    acc_cols.append(col)
                    map_keys.append(f"'{col}'")
                    map_vals.append(
                        f"COALESCE({tbl_alias}.{col}, FALSE)" if has_poly else "FALSE"
                    )
        map_expr = (
            f"MAP([{', '.join(map_keys)}]::VARCHAR[], [{', '.join(map_vals)}]::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
            if map_keys
            else "MAP([]::VARCHAR[], []::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
        )
        return acc_joins, map_expr