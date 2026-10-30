# core/mixins/mixin_context_res10.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.mixins.mixin_wide_lookups import WideTopologyLookupMixin

_DIAG_SQL_PATH = Path("core/sql/build_context_store_res10_bld_diag.sql")


class ContextStoreRes10Mixin(WideTopologyLookupMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Helper mixin for Stage 51[cite: 1]."""
    BUILDING_SUBTYPES: Tuple[str, ...]
    ROAD_CLASSES: Tuple[str, ...]
    TRANSIT_MODES: Tuple[str, ...]
    bld_agg_sql: Callable[..., str]
    topo_agg_sql: Callable[..., str]
    trans_agg_sql: Callable[..., str]

    def _build_res10_super_diag_table(self, super_atomic_expr: Optional[str]) -> None:
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_res10_super_diag ("
            "h3_res10 BIGINT, any_diag BOOLEAN, has_orphan_address BOOLEAN, "
            "has_orphan_poi BOOLEAN, is_isolated_habited_bld BOOLEAN, has_fused_superpoi BOOLEAN)"
        )
        if not super_atomic_expr or "h3_res10" not in self.get_relation_columns(super_atomic_expr):
            return
        self.conn.execute(_DIAG_SQL_PATH.read_text(encoding="utf-8").format(super_atomic_expr=super_atomic_expr))

    def _build_res10_bld_and_trans_tables(self, flt_tables: Dict[str, str]) -> None:
        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id, known_in = self.resolve_entity_id_expr(b_tbl), ", ".join(f"'{s}'" for s in self.BUILDING_SUBTYPES)
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS
                WITH bld_raw AS (
                    SELECT unnest(h3_res10)::BIGINT AS h3_res10, {b_id}::VARCHAR AS building_id,
                           NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub
                    FROM {b_tbl} WHERE h3_res10 IS NOT NULL
                ),
                bld_unnested AS (
                    SELECT r.h3_res10, r.building_id,
                           COALESCE(r.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype
                    FROM bld_raw r LEFT JOIN tmp_super_bld_cat sb ON r.building_id = sb.building_id
                )
                SELECT b.h3_res10, TRUE AS any_bld, {self.bld_agg_sql('b')}, {self.topo_agg_sql('t')},
                       COALESCE(BOOL_OR(b.subtype IN ({known_in}) AND t.building_id IS NULL), FALSE) AS is_isolated_habited_bld
                FROM bld_unnested b LEFT JOIN tmp_bld_topo_lookup t ON b.building_id = t.building_id
                GROUP BY b.h3_res10
            """)
        else:
            empty_bld = ", ".join(f"FALSE AS has_bld_{s}" for s in (*self.BUILDING_SUBTYPES, "unclassified"))
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS SELECT 0::BIGINT AS h3_res10, FALSE AS any_bld, {empty_bld}, "
                f"FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, "
                f"FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, "
                f"FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0"
            )
        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=False)
        tr_union = " UNION ALL ".join(tr_parts) if tr_parts else "SELECT 0::BIGINT AS h3_res10, ''::VARCHAR AS tok WHERE 1=0"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res10_trans AS SELECT h3_res10, TRUE AS any_trans, {self.trans_agg_sql()} FROM ({tr_union}) GROUP BY h3_res10")

    def _build_res10_accessibility_joins(
        self, fs_res9_expr: Optional[str], polyfill_exprs: Dict[Tuple[str, int], str],
        targets: List[str], profiles: List[Dict[str, Any]], active_res: int, target_sql_fn: Callable[[str, str], str]
    ) -> Tuple[List[str], str]:
        acc_cols, acc_joins, map_keys, map_vals = [], [], [], []
        if fs_res9_expr:
            target_cases = ", ".join(f"BOOL_OR({target_sql_fn(t, 'fs')}) AS tgt_{t}" for t in targets)
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_fs_targets AS SELECT fs.h3_index, {target_cases} FROM {fs_res9_expr} fs GROUP BY fs.h3_index")
        for idx, p in enumerate(profiles):
            mode, contour = str(p["mode"]), int(p["contour"])
            orig_res = int(p["origin_res"]) if "origin_res" in p else active_res
            orig_res = orig_res if orig_res in (8, 9, 10) else 9
            tbl_alias, has_poly = f"acc_{idx}", bool(fs_res9_expr and (mode, contour) in polyfill_exprs)
            if has_poly:
                t_aggs = ", ".join(f"COALESCE(BOOL_OR(ft.tgt_{t}), FALSE) AS is_{t}_{contour}_{mode}" for t in targets)
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE tmp_prof_{idx} AS SELECT p.origin_h3_cell, {t_aggs} "
                    f"FROM {polyfill_exprs[(mode, contour)]} p JOIN tmp_fs_targets ft ON p.isochrone_h3_cell = ft.h3_index GROUP BY p.origin_h3_cell"
                )
                acc_joins.append(f"LEFT JOIN tmp_prof_{idx} {tbl_alias} ON {tbl_alias}.origin_h3_cell = c.h3_res{orig_res}")
            for t in targets:
                col = f"is_{t}_{contour}_{mode}"
                if col not in acc_cols:
                    acc_cols.append(col)
                    map_keys.append(f"'{col}'")
                    map_vals.append(f"COALESCE({tbl_alias}.{col}, FALSE)" if has_poly else "FALSE")
        map_expr = (
            f"MAP([{', '.join(map_keys)}]::VARCHAR[], [{', '.join(map_vals)}]::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
            if map_keys else "MAP([]::VARCHAR[], []::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
        )
        return acc_joins, map_expr