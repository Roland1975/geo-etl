# core/logic_build_wide_feature_table_res12.py
# VERSION ID: 01

import logging
import time
from typing import Any, Dict, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_wide_feature_table_res12 import (
    WideRes12MatrixMixin,
    WideRes12TuplesMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)

__all__ = ["WideFeatureTableRes12Processor"]


class WideFeatureTableRes12Processor(
    WideRes12MatrixMixin,
    WideRes12TuplesMixin,
    BaseProcessor,
):
    """
    [REG-WIDE-01], [GLOBAL-ARC-14], [GLOBAL-ARC-31], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Dual Wide Boolean & Count Feature Table Processor at H3 Resolution 12 (NumPy / PyArrow Zero-Copy).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_empty_dual_wide_tables(
        self, out_bool_table: str, out_count_table: str
    ) -> None:
        """1. Creates 0-row SSOT-compliant wide_feature_bool_res12 and wide_feature_count_res12 tables."""
        self.create_empty_contract_relation(
            out_bool_table, ParquetContractValidator.get_wide_feature_bool_res12_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_count_table, ParquetContractValidator.get_wide_feature_count_res12_contract(), is_view=False
        )

    def process_wide_tables_res12(
        self,
        magnet_index_expr: Optional[str],
        magnet_features_expr: Optional[str],
        polyfill_exprs: Dict[Tuple[str, int], str],
        out_bool_table: str,
        out_count_table: str,
    ) -> int:
        """
        1. Filters (subtype+class) tuples >= min_footprint_pct and builds the H3 Res 12 spine.
        2. Assembles wide_feature_bool_res12 and wide_feature_count_res12 in PyArrow and materializes them.
        """
        t0 = time.time()
        if not magnet_index_expr or not magnet_features_expr:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0
        if not self.get_relation_columns(magnet_index_expr) or not self.get_relation_columns(magnet_features_expr):
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        slug_list, spine_arrow = self._prepare_tuples_and_spine(magnet_index_expr, magnet_features_expr)
        if spine_arrow.num_rows == 0:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        local_mat = self._compute_local_tuple_matrix(
            magnet_index_expr, magnet_features_expr, spine_arrow.num_rows, len(slug_list)
        )
        bool_tbl, cnt_tbl = self._assemble_wide_res12_arrow_tables(
            spine_arrow, slug_list, local_mat, polyfill_exprs
        )
        self.conn.register("v_wide12_bool_arrow", bool_tbl)
        self.conn.register("v_wide12_cnt_arrow", cnt_tbl)
        self.conn.execute(f"CREATE OR REPLACE TABLE {out_bool_table} AS SELECT * FROM v_wide12_bool_arrow ORDER BY h3_res12 ASC")
        self.conn.execute(f"CREATE OR REPLACE TABLE {out_count_table} AS SELECT * FROM v_wide12_cnt_arrow ORDER BY h3_res12 ASC")
        self.conn.unregister("v_wide12_bool_arrow")
        self.conn.unregister("v_wide12_cnt_arrow")
        log_perf(
            f"1. Dual Wide Res 12 Boolean & Count Tables ({len(slug_list)} tuples)",
            t0, "build_wide_feature_table_res12", conn=self.conn,
        )
        return len(slug_list)
