# core/logic_build_context_store_res10.py
# VERSION ID: 08

import time
import logging
from typing import Dict, Optional, Tuple

from core.base_wide_context_processor import (
    BUILDING_SUBTYPES,
    ORPHAN_DIAGNOSTIC_COLS,
    ROAD_CLASSES,
    TRANSIT_MODES,
    BaseWideContextProcessor,
    get_target_match_sql,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

__all__ = [
    "BUILDING_SUBTYPES",
    "ROAD_CLASSES",
    "TRANSIT_MODES",
    "ORPHAN_DIAGNOSTIC_COLS",
    "get_target_match_sql",
    "BaseWideContextProcessor",
    "ContextStoreRes10Processor",
]


class ContextStoreRes10Processor(BaseWideContextProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Structured Context Store Processor at H3 Resolution 10.
    Propagates upstream SuperEntity imputed building categories, Res 9 Road <-> Transit <-> Building
    topological inheritance, and the 4 orphan/diagnostic flags onto H3 Res 10 cells.
    """
    def _build_res10_super_diag_table(self, super_atomic_expr: Optional[str]) -> None:
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_res10_super_diag ("
            "h3_res10 BIGINT, any_diag BOOLEAN, has_orphan_address BOOLEAN, "
            "has_orphan_poi BOOLEAN, is_isolated_habited_bld BOOLEAN, has_fused_superpoi BOOLEAN)"
        )
        if not super_atomic_expr or "h3_res10" not in self.get_relation_columns(super_atomic_expr):
            return
        self.conn.execute(f"""
            INSERT INTO tmp_res10_super_diag
            WITH unnested_super AS (
                SELECT unnest(h3_res10)::BIGINT AS h3_res10, entity_role,
                       COALESCE(primary_cat, '') AS primary_cat, COALESCE(match_pass, '') AS match_pass,
                       best_pass, COALESCE(is_h3_fused, FALSE) AS is_h3_fused
                FROM {super_atomic_expr} WHERE h3_res10 IS NOT NULL
            )
            SELECT h3_res10,
                   (COALESCE(BOOL_OR(entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN'), FALSE)
                    OR COALESCE(BOOL_OR(entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN'), FALSE)
                    OR COALESCE(BOOL_OR(entity_role = 'BUILDING' AND primary_cat NOT IN ('<NULL>', 'unclassified', '') AND best_pass IS NULL), FALSE)
                    OR COALESCE(BOOL_OR(is_h3_fused), FALSE)) AS any_diag,
                   COALESCE(BOOL_OR(entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN'), FALSE) AS has_orphan_address,
                   COALESCE(BOOL_OR(entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN'), FALSE) AS has_orphan_poi,
                   COALESCE(BOOL_OR(entity_role = 'BUILDING' AND primary_cat NOT IN ('<NULL>', 'unclassified', '') AND best_pass IS NULL), FALSE) AS is_isolated_habited_bld,
                   COALESCE(BOOL_OR(is_h3_fused), FALSE) AS has_fused_superpoi
            FROM unnested_super WHERE h3_res10 IS NOT NULL AND h3_res10 > 0 GROUP BY h3_res10
        """)

    def process_context_store(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        fs_res9_expr: Optional[str],
        polyfill_exprs: Dict[Tuple[str, int], str],
        output_table_name: str,
        super_atomic_expr: Optional[str] = None
    ) -> None:
        t0 = time.time()
        targets = [str(t) for t in self.config["build_context_store_res10.accessibility_targets"]]
        profiles = self.config["global.routing_profiles"]
        active_res = int(self.config["global.active_h3_resolution"])
        contract = ParquetContractValidator.get_context_store_res10_contract()

        cell_unions = [
            f"SELECT unnest(h3_res10)::BIGINT AS h3_res10 FROM {tbl} WHERE h3_res10 IS NOT NULL"
            for tbl in flt_tables.values() if "h3_res10" in self.get_relation_columns(tbl)
        ]
        if super_atomic_expr and "h3_res10" in self.get_relation_columns(super_atomic_expr):
            cell_unions.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10 FROM {super_atomic_expr} WHERE h3_res10 IS NOT NULL")

        if not cell_unions:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_context_store_res10.")
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE tmp_active_res10 AS
            SELECT DISTINCT h3_res10, h3_to_parent_macro(h3_res10, 9)::BIGINT AS h3_res9, h3_to_parent_macro(h3_res10, 8)::BIGINT AS h3_res8
            FROM ({" UNION ALL ".join(cell_unions)}) WHERE h3_res10 IS NOT NULL AND h3_res10 > 0
        """)
        cnt_row = self.conn.execute("SELECT COUNT(*) FROM tmp_active_res10").fetchone()
        if not cnt_row or int(cnt_row[0]) == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.build_building_topology_lookup(flt_tables, topo_store_expr, "tmp_bld_topo_lookup", super_atomic_expr=super_atomic_expr)
        self.build_super_building_lookup(super_atomic_expr, "tmp_super_bld_cat")
        self._build_res10_super_diag_table(super_atomic_expr)

        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id = self.resolve_entity_id_expr(b_tbl)
            known_in = ", ".join(f"'{s}'" for s in BUILDING_SUBTYPES)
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
                FROM bld_unnested b LEFT JOIN tmp_bld_topo_lookup t ON b.building_id = t.building_id GROUP BY b.h3_res10
            """)
        else:
            empty_bld = ", ".join([f"FALSE AS has_bld_{s}" for s in (*BUILDING_SUBTYPES, "unclassified")])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS SELECT 0::BIGINT AS h3_res10, FALSE AS any_bld, {empty_bld}, FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0")

        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=False)
        tr_union = " UNION ALL ".join(tr_parts) if tr_parts else "SELECT 0::BIGINT AS h3_res10, ''::VARCHAR AS tok WHERE 1=0"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res10_trans AS SELECT h3_res10, TRUE AS any_trans, {self.trans_agg_sql()} FROM ({tr_union}) GROUP BY h3_res10")

        acc_cols, acc_joins, map_keys, map_vals = [], [], [], []
        if fs_res9_expr:
            target_cases = ", ".join([f"BOOL_OR({get_target_match_sql(t, 'fs')}) AS tgt_{t}" for t in targets])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_fs_targets AS SELECT fs.h3_index, {target_cases} FROM {fs_res9_expr} fs GROUP BY fs.h3_index")

        for idx, p in enumerate(profiles):
            mode, contour = str(p["mode"]), int(p["contour"])
            orig_res = int(p["origin_res"]) if "origin_res" in p else active_res
            orig_res = orig_res if orig_res in (8, 9, 10) else 9
            tbl_alias = f"acc_{idx}"
            has_poly = bool(fs_res9_expr and (mode, contour) in polyfill_exprs)
            if has_poly:
                t_aggs = ", ".join([f"COALESCE(BOOL_OR(ft.tgt_{t}), FALSE) AS is_{t}_{contour}_{mode}" for t in targets])
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_prof_{idx} AS SELECT p.origin_h3_cell, {t_aggs} FROM {polyfill_exprs[(mode, contour)]} p JOIN tmp_fs_targets ft ON p.isochrone_h3_cell = ft.h3_index GROUP BY p.origin_h3_cell")
                acc_joins.append(f"LEFT JOIN tmp_prof_{idx} {tbl_alias} ON {tbl_alias}.origin_h3_cell = c.h3_res{orig_res}")
            for t in targets:
                col = f"is_{t}_{contour}_{mode}"
                if col not in acc_cols:
                    acc_cols.append(col)
                    map_keys.append(f"'{col}'")
                    map_vals.append(f"COALESCE({tbl_alias}.{col}, FALSE)" if has_poly else "FALSE")

        bld_struct = ", ".join([f"'has_bld_{s}': COALESCE(bt.has_bld_{s}, FALSE)" for s in (*BUILDING_SUBTYPES, "unclassified")])
        base_topo_cols = [f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)]
        topo_struct = ", ".join(
            [f"'{c}': COALESCE(bt.{c}, FALSE)" for c in base_topo_cols]
            + [
                "'has_orphan_address': COALESCE(sd.has_orphan_address, FALSE)",
                "'has_orphan_poi': COALESCE(sd.has_orphan_poi, FALSE)",
                "'is_isolated_habited_bld': (COALESCE(bt.is_isolated_habited_bld, FALSE) OR COALESCE(sd.is_isolated_habited_bld, FALSE))",
                "'has_fused_superpoi': COALESCE(sd.has_fused_superpoi, FALSE)",
            ]
        )
        trans_struct = ", ".join([f"'has_road_{rc}': COALESCE(tr.has_road_{rc}, FALSE)" for rc in ROAD_CLASSES] + [f"'has_route_{m}': COALESCE(tr.has_route_{m}, FALSE)" for m in TRANSIT_MODES] + [f"'has_stop_{m}': COALESCE(tr.has_stop_{m}, FALSE)" for m in TRANSIT_MODES])
        map_expr = f"MAP([{', '.join(map_keys)}]::VARCHAR[], [{', '.join(map_vals)}]::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)" if map_keys else "MAP([]::VARCHAR[], []::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT c.h3_res10::BIGINT AS h3_res10, c.h3_res9::BIGINT AS h3_res9, c.h3_res8::BIGINT AS h3_res8,
                   (COALESCE(bt.any_bld, FALSE) OR COALESCE(tr.any_trans, FALSE) OR COALESCE(sd.any_diag, FALSE))::BOOLEAN AS is_eligible_for_res11,
                   {{{bld_struct}}} AS building_type, {{{topo_struct}}} AS topology_type, {{{trans_struct}}} AS transportation_type, {map_expr} AS accessibility_flags
            FROM tmp_active_res10 c
            LEFT JOIN tmp_res10_bld_topo bt ON c.h3_res10 = bt.h3_res10
            LEFT JOIN tmp_res10_trans tr ON c.h3_res10 = tr.h3_res10
            LEFT JOIN tmp_res10_super_diag sd ON c.h3_res10 = sd.h3_res10
            {" ".join(acc_joins)}
            ORDER BY c.h3_res10, c.h3_res9, c.h3_res8
        """)
        log_perf("1. Context Store Res 10 STRUCT & MAP Consolidation", t0, "build_context_store_res10", conn=self.conn)