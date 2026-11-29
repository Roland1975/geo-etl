# core/logic_build_wide_feature_table_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_wide_feature_table_res12 import (
    WideRes12BlindSpotsMixin,
    WideRes12MatrixMixin,
    WideRes12SvgReportMixin,
    WideRes12TuplesMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)

__all__ = ["WideFeatureTableRes12Processor"]


class WideFeatureTableRes12Processor(
    WideRes12BlindSpotsMixin,
    WideRes12SvgReportMixin,
    WideRes12MatrixMixin,
    WideRes12TuplesMixin,
    BaseProcessor,
):
    """
    [REG-WIDE-01], [REG-WIDE-02], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-27], [GLOBAL-ARC-31],
    [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50], [GLOBAL-ARC-51] & [TOOL-AUDIT-00]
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
        tt_edges_expr: Optional[str],
        out_bool_table: str,
        out_count_table: str,
        origins_res11_expr: Optional[str] = None,
        targets_0d_expr: Optional[str] = None,
        targets_1d_expr: Optional[str] = None,
        targets_2d_s1_expr: Optional[str] = None,
        targets_2d_sn_expr: Optional[str] = None,
        reports_out_dir: Optional[Path] = None,
        elected_poles_expr: Optional[str] = None,
        origin_map_expr: Optional[str] = None,
        division_lookup_expr: Optional[str] = None,
        div_bridge_expr: Optional[str] = None,
        div_contours_expr: Optional[str] = None,
    ) -> int:
        """
        1. Selects qualifying individual tuples + macro_feature_group rows and builds the H3 Res 12 spine.
        2. Assembles wide_feature_bool_res12 and wide_feature_count_res12 across 4 modes and emits ASCII audit.
        """
        t0 = time.time()
        if not magnet_index_expr or not magnet_features_expr:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0
        if not self.get_relation_columns(magnet_index_expr) or not self.get_relation_columns(magnet_features_expr):
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        slug_meta_list, spine_arrow = self._prepare_tuples_and_spine(
            magnet_index_expr=magnet_index_expr,
            magnet_features_expr=magnet_features_expr,
            origins_res11_expr=origins_res11_expr,
            targets_0d_expr=targets_0d_expr,
            targets_1d_expr=targets_1d_expr,
            targets_2d_s1_expr=targets_2d_s1_expr,
            targets_2d_sn_expr=targets_2d_sn_expr,
            elected_poles_expr=elected_poles_expr,
            origin_map_expr=origin_map_expr,
        )
        if spine_arrow.num_rows == 0:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        local_mat = self._compute_local_tuple_matrix(
            spine_arrow.num_rows, len(slug_meta_list)
        )
        bool_tbl, cnt_tbl, iso_col_specs = self._assemble_wide_res12_arrow_tables(
            spine_arrow, slug_meta_list, local_mat, tt_edges_expr
        )
        del local_mat, spine_arrow
        self.conn.execute(
            "DROP TABLE IF EXISTS tmp_wide12_local_entities; "
            "DROP TABLE IF EXISTS tmp_wide12_entity_res12_targets; "
            "DROP TABLE IF EXISTS tmp_wide12_res9_single_agg; "
            "DROP TABLE IF EXISTS tmp_wide12_res9_multi_ent; "
            "DROP TABLE IF EXISTS tmp_wide12_iso_origins; "
            "DROP TABLE IF EXISTS tmp_wide12_iso_uncovered_origins; "
            "DROP TABLE IF EXISTS tmp_wide12_spine; "
            "DROP TABLE IF EXISTS tmp_wide12_origins_r11;"
        )
        self.conn.register("v_wide12_bool_arrow", bool_tbl)
        try:
            self.conn.execute(f"CREATE OR REPLACE TABLE {out_bool_table} AS SELECT * FROM v_wide12_bool_arrow")
        finally:
            self.conn.unregister("v_wide12_bool_arrow")
        del bool_tbl
        self.conn.register("v_wide12_cnt_arrow", cnt_tbl)
        try:
            self.conn.execute(f"CREATE OR REPLACE TABLE {out_count_table} AS SELECT * FROM v_wide12_cnt_arrow")
        finally:
            self.conn.unregister("v_wide12_cnt_arrow")
        del cnt_tbl
        log_perf(
            f"1. Dual Wide Res 12 Boolean & Count Tables ({len(slug_meta_list)} tuples/groups)",
            t0, "build_wide_feature_table_res12", conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["build_wide_feature_table_res12.export_ascii_reports"]):
            self.generate_wide_res12_audit_report(
                reports_out_dir, out_count_table, slug_meta_list, iso_col_specs
            )
            self.generate_wide_res12_blind_spots_audit(
                out_dir=reports_out_dir,
                bool_expr=out_bool_table,
                count_expr=out_count_table,
                magnet_index_expr=magnet_index_expr,
                origins_res11_expr=origins_res11_expr,
                targets_0d_expr=targets_0d_expr,
                targets_1d_expr=targets_1d_expr,
                targets_2d_s1_expr=targets_2d_s1_expr,
                targets_2d_sn_expr=targets_2d_sn_expr,
                tt_edges_expr=tt_edges_expr,
                division_lookup_expr=division_lookup_expr,
                div_bridge_expr=div_bridge_expr,
                div_contours_expr=div_contours_expr,
            )
        return len(slug_meta_list)
