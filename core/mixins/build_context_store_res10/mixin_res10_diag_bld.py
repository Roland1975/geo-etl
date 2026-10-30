# core/mixins/build_context_store_res10/mixin_res10_diag_bld.py
# VERSION ID: 02

from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from core.mixins.base_wide_context import WideTopologyLookupMixin

_DIAG_SQL_PATH = Path("core/sql/build_context_store_res10_bld_diag.sql")


class Res10DiagBldMixin(WideTopologyLookupMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] SuperEntity diagnostic & building/transport tables for Res 10."""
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
        self.conn.execute(
            _DIAG_SQL_PATH.read_text(encoding="utf-8").format(super_atomic_expr=super_atomic_expr)
        )

    def _build_res10_bld_and_trans_tables(self, flt_tables: Dict[str, str]) -> None:
        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id = self.resolve_entity_id_expr(b_tbl)
            known_in = ", ".join(f"'{s}'" for s in self.BUILDING_SUBTYPES)
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS
                WITH bld_raw AS (
                    SELECT unnest(h3_res10)::BIGINT AS h3_res10, {b_id}::VARCHAR AS building_id,
                           NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub
                    FROM {b_tbl} WHERE h3_res10 IS NOT NULL
                ),
                bld_unnested AS (
                    SELECT r.h3_res10, r.building_id,
                           COALESCE(r.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype,
                           sb.topo_match_status
                    FROM bld_raw r LEFT JOIN tmp_super_bld_cat sb ON r.building_id = sb.building_id
                )
                SELECT b.h3_res10, TRUE AS any_bld, {self.bld_agg_sql('b')}, {self.topo_agg_sql('t')},
                       COALESCE(
                           BOOL_OR(b.subtype IN ({known_in}) AND COALESCE(b.topo_match_status = 'ISOLATED_UNMATCHED', t.building_id IS NULL)),
                           FALSE
                       ) AS is_isolated_habited_bld
                FROM bld_unnested b LEFT JOIN tmp_bld_topo_lookup t ON b.building_id = t.building_id
                GROUP BY b.h3_res10
            """)
        else:
            empty_bld = ", ".join(
                f"FALSE AS has_bld_{s}" for s in (*self.BUILDING_SUBTYPES, "unclassified")
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS SELECT 0::BIGINT AS h3_res10, FALSE AS any_bld, {empty_bld}, "
                f"FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, "
                f"FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, "
                f"FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0"
            )
        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=False)
        tr_union = (
            " UNION ALL ".join(tr_parts)
            if tr_parts
            else "SELECT 0::BIGINT AS h3_res10, ''::VARCHAR AS tok WHERE 1=0"
        )
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_res10_trans AS "
            f"SELECT h3_res10, TRUE AS any_trans, {self.trans_agg_sql()} FROM ({tr_union}) GROUP BY h3_res10"
        )