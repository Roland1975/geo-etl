# core/logic_build_wide_feature_table_res11.py
# VERSION ID: 13

import logging
from pathlib import Path
import time
from typing import Dict, Optional

from core.base_wide_context_processor import (
    BUILDING_SUBTYPES,
    ROAD_CLASSES,
    TRANSIT_MODES,
    BaseWideContextProcessor,
)
from core.mixins.build_wide_feature_table_res11 import WideFeatureTableRes11Mixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_CLIP_RES11_SQL = Path("core/sql/build_wide_feature_table_res11_clip.sql")

__all__ = ["WideFeatureTableRes11Processor"]


class WideFeatureTableRes11Processor(WideFeatureTableRes11Mixin, BaseWideContextProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Wide Boolean Feature Table Processor inheriting WideFeatureTableRes11Mixin[cite: 1].
    """

    def process_wide_table(
        self,
        context_res10_expr: Optional[str],
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        output_table_name: str,
        only_eligible_res10_cells: bool = True,
        super_atomic_expr: Optional[str] = None,
    ) -> None:
        t0 = time.time()
        contract = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        if not context_res10_expr:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return
        elig_filter = "WHERE is_eligible_for_res11 = TRUE" if only_eligible_res10_cells else ""
        res_cnt = self.conn.execute(
            f"SELECT COUNT(*) FROM {context_res10_expr} {elig_filter}"
        ).fetchone()
        if not res_cnt or int(res_cnt[0]) == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        clip_sql = _CLIP_RES11_SQL.read_text(encoding="utf-8").format(
            context_res10_expr=context_res10_expr, elig_filter=elig_filter
        )
        self.conn.execute(clip_sql)

        self.build_building_topology_lookup(
            flt_tables,
            topo_store_expr,
            "tmp_bld_topo_lookup_11",
            super_atomic_expr=super_atomic_expr,
        )
        self.build_super_building_lookup(super_atomic_expr, "tmp_super_bld_cat_11")
        self._build_res11_orphan_diag_table(flt_tables, super_atomic_expr)
        self._build_res11_bld_and_trans_tables(flt_tables)

        bld_select = ", ".join([
            f"COALESCE(bt.has_bld_{s}, FALSE)::BOOLEAN AS has_bld_{s}"
            for s in (*BUILDING_SUBTYPES, "unclassified")
        ])
        base_topo_cols = (
            [f"is_face_to_{rc}" for rc in ROAD_CLASSES]
            + ["is_facing_road_with_tram", "is_facing_road_with_bus"]
            + [f"has_pass_{i}" for i in range(1, 5)]
        )
        topo_select = ", ".join(
            [f"COALESCE(bt.{c}, FALSE)::BOOLEAN AS {c}" for c in base_topo_cols]
            + [
                "COALESCE(od.has_orphan_address, FALSE)::BOOLEAN AS has_orphan_address",
                "COALESCE(od.has_orphan_poi, FALSE)::BOOLEAN AS has_orphan_poi",
                "COALESCE(bt.is_isolated_habited_bld, FALSE)::BOOLEAN AS is_isolated_habited_bld",
                "COALESCE(od.has_fused_superpoi, FALSE)::BOOLEAN AS has_fused_superpoi",
            ]
        )
        tr_select = ", ".join(
            [f"COALESCE(tr.has_road_{rc}, FALSE)::BOOLEAN AS has_road_{rc}" for rc in ROAD_CLASSES]
            + [f"COALESCE(tr.has_route_{m}, FALSE)::BOOLEAN AS has_route_{m}" for m in TRANSIT_MODES]
            + [f"COALESCE(tr.has_stop_{m}, FALSE)::BOOLEAN AS has_stop_{m}" for m in TRANSIT_MODES]
        )
        flag_cols = ParquetContractValidator.get_accessibility_flag_columns(self.config)
        if flag_cols:
            flag_proj = ", ".join([
                f"COALESCE(map_extract(c.accessibility_flags, {repr(fc)})[1], FALSE)::BOOLEAN AS {fc}"
                for fc in flag_cols
            ])
            extra_flags = f", {flag_proj}"
        else:
            extra_flags = ""

        self.conn.execute(
            f"CREATE TABLE {output_table_name} AS "
            f"SELECT c.h3_res11::BIGINT AS h3_res11, c.h3_res10::BIGINT AS h3_res10, "
            f"c.h3_res9::BIGINT AS h3_res9, c.h3_res8::BIGINT AS h3_res8, "
            f"{bld_select}, {topo_select}, {tr_select}{extra_flags} "
            f"FROM tmp_target_res11 c "
            f"LEFT JOIN tmp_res11_bld_topo bt ON c.h3_res11 = bt.h3_res11 "
            f"LEFT JOIN tmp_res11_trans tr ON c.h3_res11 = tr.h3_res11 "
            f"LEFT JOIN tmp_res11_orphan_diag od ON c.h3_res11 = od.h3_res11 "
            f"ORDER BY c.h3_res11, c.h3_res10, c.h3_res9, c.h3_res8"
        )
        log_perf(
            "1. Targeted Res 11 C++ Clipping & Flat Boolean Unpacking",
            t0,
            "build_wide_feature_table_res11",
            conn=self.conn,
        )