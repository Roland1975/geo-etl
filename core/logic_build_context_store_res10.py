# core/logic_build_context_store_res10.py
# VERSION ID: 12

import logging
import time
from typing import Dict, Optional, Tuple

from core.base_wide_context_processor import (
    BUILDING_SUBTYPES,
    ORPHAN_DIAGNOSTIC_COLS,
    ROAD_CLASSES,
    TRANSIT_MODES,
    BaseWideContextProcessor,
    get_target_match_sql,
)
from core.mixins.build_context_store_res10 import ContextStoreRes10Mixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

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


class ContextStoreRes10Processor(ContextStoreRes10Mixin, BaseWideContextProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Structured Context Store Processor
    at H3 Resolution 10 inheriting ContextStoreRes10Mixin and BaseWideContextProcessor[cite: 1].
    """

    def process_context_store(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        fs_res9_expr: Optional[str],
        polyfill_exprs: Dict[Tuple[str, int], str],
        output_table_name: str,
        super_atomic_expr: Optional[str] = None,
    ) -> None:
        t0 = time.time()
        targets = [str(t) for t in self.config["build_context_store_res10.accessibility_targets"]]
        profiles = self.config["global.routing_profiles"]
        active_res = int(self.config["global.active_h3_resolution"])
        contract = ParquetContractValidator.get_context_store_res10_contract()

        cell_unions = [
            f"SELECT unnest(h3_res10)::BIGINT AS h3_res10 FROM {tbl} WHERE h3_res10 IS NOT NULL"
            for tbl in flt_tables.values()
            if "h3_res10" in self.get_relation_columns(tbl)
        ]
        if super_atomic_expr and "h3_res10" in self.get_relation_columns(super_atomic_expr):
            cell_unions.append(
                f"SELECT unnest(h3_res10)::BIGINT AS h3_res10 "
                f"FROM {super_atomic_expr} WHERE h3_res10 IS NOT NULL"
            )
        if not cell_unions:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_active_res10 AS "
            f"SELECT DISTINCT h3_res10, h3_to_parent_macro(h3_res10, 9)::BIGINT AS h3_res9, "
            f"h3_to_parent_macro(h3_res10, 8)::BIGINT AS h3_res8 "
            f"FROM ({' UNION ALL '.join(cell_unions)}) "
            f"WHERE h3_res10 IS NOT NULL AND h3_res10 > 0"
        )
        cnt_row = self.conn.execute("SELECT COUNT(*) FROM tmp_active_res10").fetchone()
        if not cnt_row or int(cnt_row[0]) == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.build_building_topology_lookup(
            flt_tables, topo_store_expr, "tmp_bld_topo_lookup", super_atomic_expr=super_atomic_expr
        )
        self.build_super_building_lookup(super_atomic_expr, "tmp_super_bld_cat")
        self._build_res10_super_diag_table(super_atomic_expr)
        self._build_res10_bld_and_trans_tables(flt_tables)
        acc_joins, map_expr = self._build_res10_accessibility_joins(
            fs_res9_expr, polyfill_exprs, targets, profiles, active_res, get_target_match_sql
        )

        bld_struct = ", ".join([
            f"'has_bld_{s}': COALESCE(bt.has_bld_{s}, FALSE)"
            for s in (*BUILDING_SUBTYPES, "unclassified")
        ])
        base_topo_cols = (
            [f"is_face_to_{rc}" for rc in ROAD_CLASSES]
            + ["is_facing_road_with_tram", "is_facing_road_with_bus"]
            + [f"has_pass_{i}" for i in range(1, 5)]
        )
        topo_struct = ", ".join(
            [f"'{c}': COALESCE(bt.{c}, FALSE)" for c in base_topo_cols]
            + [
                "'has_orphan_address': COALESCE(sd.has_orphan_address, FALSE)",
                "'has_orphan_poi': COALESCE(sd.has_orphan_poi, FALSE)",
                "'is_isolated_habited_bld': (COALESCE(bt.is_isolated_habited_bld, FALSE) "
                "OR COALESCE(sd.is_isolated_habited_bld, FALSE))",
                "'has_fused_superpoi': COALESCE(sd.has_fused_superpoi, FALSE)",
            ]
        )
        trans_struct = ", ".join(
            [f"'has_road_{rc}': COALESCE(tr.has_road_{rc}, FALSE)" for rc in ROAD_CLASSES]
            + [f"'has_route_{m}': COALESCE(tr.has_route_{m}, FALSE)" for m in TRANSIT_MODES]
            + [f"'has_stop_{m}': COALESCE(tr.has_stop_{m}, FALSE)" for m in TRANSIT_MODES]
        )
        self.conn.execute(
            f"CREATE TABLE {output_table_name} AS "
            f"SELECT c.h3_res10::BIGINT AS h3_res10, c.h3_res9::BIGINT AS h3_res9, "
            f"c.h3_res8::BIGINT AS h3_res8, "
            f"(COALESCE(bt.any_bld, FALSE) OR COALESCE(tr.any_trans, FALSE) "
            f"OR COALESCE(sd.any_diag, FALSE))::BOOLEAN AS is_eligible_for_res11, "
            f"{{{bld_struct}}} AS building_type, {{{topo_struct}}} AS topology_type, "
            f"{{{trans_struct}}} AS transportation_type, {map_expr} AS accessibility_flags "
            f"FROM tmp_active_res10 c "
            f"LEFT JOIN tmp_res10_bld_topo bt ON c.h3_res10 = bt.h3_res10 "
            f"LEFT JOIN tmp_res10_trans tr ON c.h3_res10 = tr.h3_res10 "
            f"LEFT JOIN tmp_res10_super_diag sd ON c.h3_res10 = sd.h3_res10 "
            f"{' '.join(acc_joins)} ORDER BY c.h3_res10, c.h3_res9, c.h3_res8"
        )
        log_perf(
            "1. Context Store Res 10 STRUCT & MAP Consolidation",
            t0,
            "build_context_store_res10",
            conn=self.conn,
        )