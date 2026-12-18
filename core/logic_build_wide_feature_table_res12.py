# core/logic_build_wide_feature_table_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_wide_feature_table_res12 import (
    WideRes12BlindSpotsMixin,
    WideRes12MatrixMixin,
    WideRes12RadialOffsetMixin,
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
    WideRes12RadialOffsetMixin,
    WideRes12MatrixMixin,
    WideRes12TuplesMixin,
    BaseProcessor,
):
    """
    [REG-WIDE-01], [REG-WIDE-02], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-27], [GLOBAL-ARC-31],
    [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50], [GLOBAL-ARC-51] & [TOOL-AUDIT-00]
    Dual Wide Boolean & Count Feature Table Processor at H3 Resolution 12 (Streaming Z-Order PyArrow Chunks).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.bool_chunks_dir: Optional[Path] = None
        self.count_chunks_dir: Optional[Path] = None
        self.borders_dir: Optional[Path] = None
        self._persist_borders_dir: Optional[Path] = None
        self.last_slug_meta_list: List[Dict[str, Any]] = []
        self.last_iso_col_specs: List[Tuple[str, str, int, str]] = []

    def _create_empty_dual_wide_tables(
        self, out_bool_table: str, out_count_table: str
    ) -> None:
        """1. Creates 0-row SSOT-compliant wide_feature_bool_res12 and wide_feature_count_res12 tables."""
        self.bool_chunks_dir = None
        self.count_chunks_dir = None
        self.borders_dir = None
        self._persist_borders_dir = None
        self.last_slug_meta_list = []
        self.last_iso_col_specs = []
        for tbl_name in (out_bool_table, out_count_table):
            self.conn.execute(f"DROP VIEW IF EXISTS {tbl_name}; DROP TABLE IF EXISTS {tbl_name}")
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
        chunk_rows: Optional[int] = None,
        borders_out_dir: Optional[Path] = None,
    ) -> int:
        """
        1. Selects qualifying individual tuples + macro_feature_group rows and builds the H3 Res 12 spine.
        2. Streams wide_feature_bool_res12 and wide_feature_count_res12 chunks across 4 modes and binds Zero-RAM views.
        """
        t0 = time.time()
        if not magnet_index_expr or not magnet_features_expr:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0
        if not self.get_relation_columns(magnet_index_expr) or not self.get_relation_columns(magnet_features_expr):
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        slug_meta_list, num_r12 = self._prepare_tuples_and_spine(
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
        if num_r12 == 0:
            self._create_empty_dual_wide_tables(out_bool_table, out_count_table)
            return 0

        persist_borders = bool(self.config["build_wide_feature_table_res12.persist_intermediate_borders"])
        persist_root = borders_out_dir if borders_out_dir is not None else reports_out_dir
        self._persist_borders_dir = (persist_root / "debug_borders") if (persist_borders and persist_root is not None) else None
        _, bool_chunks_dir = self.create_temp_workspace("wide12_bool")
        _, count_chunks_dir = self.create_temp_workspace("wide12_cnt")
        extra_kw: Dict[str, Any] = {"chunk_rows": chunk_rows} if chunk_rows is not None else {}
        iso_col_specs = self._assemble_wide_res12_arrow_tables(
            num_r12, slug_meta_list, tt_edges_expr, bool_chunks_dir, count_chunks_dir, **extra_kw
        )
        self.conn.execute(
            "DROP VIEW IF EXISTS tmp_wide12_res9_single_agg; "
            "DROP VIEW IF EXISTS tmp_wide12_res9_multi_ent; "
            "DROP TABLE IF EXISTS tmp_wide12_local_entities; "
            "DROP TABLE IF EXISTS tmp_wide12_entity_res12_targets; "
            "DROP TABLE IF EXISTS tmp_wide12_res9_base; "
            "DROP TABLE IF EXISTS tmp_wide12_tgt_single_agg; "
            "DROP TABLE IF EXISTS tmp_wide12_tgt_single_r10; "
            "DROP TABLE IF EXISTS tmp_wide12_tgt_single_r9; "
            "DROP TABLE IF EXISTS tmp_wide12_tgt_single_r8; "
            "DROP TABLE IF EXISTS tmp_wide12_win_sc; "
            "DROP TABLE IF EXISTS tmp_wide12_tgt_multi_ent; "
            "DROP TABLE IF EXISTS tmp_wide12_cell_coords; "
            "DROP TABLE IF EXISTS tmp_wide12_tier_edges; "
            "DROP TABLE IF EXISTS tmp_wide12_iso_origins; "
            "DROP TABLE IF EXISTS tmp_wide12_iso_uncovered_origins; "
            "DROP TABLE IF EXISTS tmp_wide12_selected_tuples; "
            "DROP TABLE IF EXISTS tmp_wide12_spine; "
            "DROP TABLE IF EXISTS tmp_wide12_origins_r11;"
        )
        self.bool_chunks_dir = bool_chunks_dir
        self.count_chunks_dir = count_chunks_dir
        self.last_slug_meta_list = slug_meta_list
        self.last_iso_col_specs = iso_col_specs
        self.conn.execute(f"DROP VIEW IF EXISTS {out_bool_table}; DROP TABLE IF EXISTS {out_bool_table}")
        self.conn.execute(f"DROP VIEW IF EXISTS {out_count_table}; DROP TABLE IF EXISTS {out_count_table}")
        self.create_chunks_view(out_bool_table, bool_chunks_dir)
        self.create_chunks_view(out_count_table, count_chunks_dir)
        log_perf(
            f"1. Dual Wide Res 12 Boolean & Count Tables ({len(slug_meta_list)} tuples/groups)",
            t0, "build_wide_feature_table_res12", conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["build_wide_feature_table_res12.export_ascii_reports"]):
            self.generate_wide_res12_audit_report(
                reports_out_dir, out_count_table, slug_meta_list, iso_col_specs
            )
            if bool(self.config["build_wide_feature_table_res12.run_blind_spots_inline"]):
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
