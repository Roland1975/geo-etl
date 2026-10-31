# core/logic_reduce_res8_reports.py
# VERSION ID: 29

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.reduce_res8_reports import (
    ReduceAnalyticalRendererMixin,
    ReduceReportRendererMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, log_perf
from core.utils.utils_reduce_reports import hydrate_cartesian_cube_query
from core.utils.utils_stats import get_theme_dimensions

logger = logging.getLogger(__name__)
_REDUCE_SQL_DIR = Path("core/sql/reduce_res8")

__all__ = ["hydrate_cartesian_cube_query", "Res8ReportsReduceProcessor"]


class Res8ReportsReduceProcessor(
    ReduceReportRendererMixin, ReduceAnalyticalRendererMixin, BaseProcessor
):
    """
    [TOOL-STATS-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-44] Reduce Phase: Partitioned Late Cartesian
    Hydration, Zero-RAM Virtual VIEW OLAP Parquet Data Mart & Multi-Level ASCII Reports Processor.
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def build_reduced_datamart_table(self, output_table_name: str) -> None:
        rep_rows = self.conn.execute(
            "SELECT DISTINCT report_id FROM v_cube "
            "WHERE COALESCE(section_id, 'multi_dim') = 'multi_dim' ORDER BY report_id ASC"
        ).fetchall()
        report_ids = [str(r[0]) for r in rep_rows if r[0] is not None]
        if not report_ids:
            self.create_empty_contract_relation(
                output_table_name,
                ParquetContractValidator.get_reduced_reports_contract(),
                is_view=True,
            )
            return

        _, chunks_dir = self.create_temp_workspace("reduce_datamart_chunks")
        row_group_size = int(self.config["global.parquet_row_group_size"])
        total = len(report_ids)
        views_tpl = (_REDUCE_SQL_DIR / "01_datamart_sparse_views.sql").read_text(encoding="utf-8")
        select_sql = (_REDUCE_SQL_DIR / "02_datamart_cartesian_select.sql").read_text(encoding="utf-8").strip().rstrip(";")

        for idx, rep_id in enumerate(report_ids, start=1):
            logger.info(
                f"   ⏳ [Reduce DataMart {idx}/{total}] Hydrating & exporting chunk for '{rep_id}'... "
                f"| {format_dual_docker_telemetry()}"
            )
            chunk_path = chunks_dir / f"chunk_{idx:03d}_{rep_id}.parquet"
            self.conn.execute(views_tpl.replace("{report_filter}", f"AND report_id = '{rep_id}'"))
            self.conn.execute(
                f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )

        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            order_by=(
                "report_id ASC, stage_id ASC, h3_res ASC, n_obs DESC, "
                "dim_1 ASC, dim_2 ASC, dim_3 ASC, dim_4 ASC, dim_5 ASC"
            ),
        )

    def process_reports(
        self,
        cube_path: Path,
        out_dir: Path,
        resolution: Optional[int] = None,
        cell_filter: Optional[List[int]] = None,
        output_table_name: Optional[str] = None,
        export_ascii: bool = True,
    ) -> int:
        active_res = (
            int(resolution)
            if resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        where_cell = (
            f"WHERE macro_cell_res8 IN ({', '.join(str(c) for c in cell_filter)})"
            if cell_filter else ""
        )
        cube_cols = self.get_relation_columns(f"read_parquet('{cube_path.as_posix()}')")
        proj_sql = (
            "*"
            if "h3_res" in cube_cols
            else f"*, {active_res}::INTEGER AS h3_res, macro_cell_res8::BIGINT AS h3_cell"
        )
        self.conn.execute(
            f"CREATE OR REPLACE TEMP VIEW v_cube AS "
            f"SELECT {proj_sql} FROM read_parquet('{cube_path.as_posix()}') {where_cell}"
        )
        if output_table_name:
            self.build_reduced_datamart_table(output_table_name)
        if export_ascii:
            self._reduce_cube_overview(out_dir, active_res)
            self._reduce_thematic_reports(out_dir, get_theme_dimensions(self.config))
            self._reduce_analytical_stages(out_dir, active_res)
        log_perf(
            f"1. Reduce Phase Late Cartesian Hydrated Reports (Res {active_res})",
            t0,
            f"reduce_res8_reports_res{active_res}",
            conn=self.conn,
        )
        return len(list(out_dir.rglob("*.txt")))