# core/logic_reduce_res8_reports.py
# VERSION ID: 24

import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import format_dual_docker_telemetry, log_perf
from core.utils_reduce_reports import (
    hydrate_cartesian_cube_query,
    render_super_entity_report,
    resolve_target_res_filter,
    write_report_txt,
)
from core.utils_stats import (
    ENTITY_STAGES,
    REDUCED_DATAMART_SQL,
    format_ascii_table,
    get_stage_cube_dimensions,
    get_theme_dimensions,
)

logger = logging.getLogger(__name__)

__all__ = ["hydrate_cartesian_cube_query", "Res8ReportsReduceProcessor"]


class Res8ReportsReduceProcessor(BaseProcessor):
    """
    [TOOL-STATS-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-44] Reduce Phase: Partitioned Late Cartesian Hydration,
    Zero-RAM Virtual VIEW OLAP Parquet Data Mart & Multi-Level Progressive ASCII Reports Processor.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def build_reduced_datamart_table(self, output_table_name: str) -> None:
        report_ids = [
            str(r[0]) for r in self.conn.execute(
                "SELECT DISTINCT report_id FROM v_cube WHERE COALESCE(section_id, 'multi_dim') = 'multi_dim' ORDER BY report_id ASC"
            ).fetchall() if r[0] is not None
        ]
        if not report_ids:
            self.create_empty_contract_relation(
                output_table_name, ParquetContractValidator.get_reduced_reports_contract(), is_view=True
            )
            return

        _, chunks_dir = self.create_temp_workspace("reduce_datamart_chunks")
        row_group_size = int(self.config["global.parquet_row_group_size"])
        total = len(report_ids)
        sql_tpl = REDUCED_DATAMART_SQL.strip().rstrip(";")

        for idx, rep_id in enumerate(report_ids, start=1):
            logger.info(
                f"   ⏳ [Reduce DataMart {idx}/{total}] Hydrating & exporting chunk for '{rep_id}'... "
                f"| {format_dual_docker_telemetry()}"
            )
            chunk_path = chunks_dir / f"chunk_{idx:03d}_{rep_id}.parquet"
            rep_sql = sql_tpl.replace("{report_filter}", f"AND report_id = '{rep_id}'")
            self.conn.execute(
                f"COPY ({rep_sql}) TO '{chunk_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )

        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            order_by="report_id ASC, stage_id ASC, h3_res ASC, n_obs DESC, dim_1 ASC, dim_2 ASC, dim_3 ASC, dim_4 ASC, dim_5 ASC"
        )

    def _reduce_cube_overview(self, out_dir: Path, resolution: int) -> None:
        rows = self.conn.execute(f"""
            SELECT CASE WHEN macro_cell_res8 = 0 THEN '0 (Out-of-TOI)' ELSE printf('%x', macro_cell_res8) END,
                   COUNT(DISTINCT report_id), SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_store' AND h3_res = 8),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_entity_clipped_store' AND h3_res = {resolution}),
                   SUM(n_obs) FILTER (WHERE stage_id = 'filter_entity_store' AND h3_res = {resolution}),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_division_store' AND h3_res = {resolution}),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_super_entity_store' AND COALESCE(section_id, 'multi_dim') = 'multi_dim' AND h3_res = {resolution}),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_feature_store' AND h3_res = {resolution}),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_context_store_res10' AND h3_res = 10),
                   SUM(n_obs) FILTER (WHERE stage_id = 'build_wide_feature_table_res11' AND h3_res = 11)
            FROM v_cube GROUP BY macro_cell_res8 ORDER BY CASE WHEN macro_cell_res8 = 0 THEN 1 ELSE 0 END ASC, macro_cell_res8 ASC
        """).fetchall()
        headers = ("H3 Res 8 Cell", "Reports", "Entity Store", "Clipped Store", "Filtered Store", "Division Store", "SuperEntity", "Feature Store", "Context Res 10", "Wide Res 11")
        fmt_rows = [(str(r[0]), str(int(r[1] or 0)), *[f"{int(r[i] or 0):,}" for i in range(2, 10)]) for r in rows]
        lines = ["=" * 145, f"MAP-REDUCE CUBE SUMMARY — ATOMIC DATA MARTS (Res {resolution})", "=" * 145, "", format_ascii_table(headers, fmt_rows), ""]
        write_report_txt(out_dir / f"00_datamart_res8_cube_summary_res{resolution}.txt", lines, len(fmt_rows), out_dir)

    def _reduce_thematic_reports(self, out_dir: Path, theme_dims: Dict[str, List[str]]) -> None:
        addr_limit = int(self.config["reduce_res8_reports.addresses_report_limit"])
        for schema_name, dims in theme_dims.items():
            max_dims = max(1, min(5, len(dims)))
            levels = list(range(2, max_dims + 1)) if max_dims >= 2 else [1]
            row_limit = addr_limit if schema_name == "addresses_address" else None
            for stage in ENTITY_STAGES:
                res_flt = resolve_target_res_filter(self.conn, schema_name, stage)
                tot_row = self.conn.execute(
                    f"SELECT COALESCE(SUM(n_obs), 0)::BIGINT, COALESCE(SUM(n_active), 0)::BIGINT FROM v_cube "
                    f"WHERE report_id = '{schema_name}' AND stage_id = '{stage}' AND COALESCE(section_id, 'multi_dim') = 'multi_dim'{res_flt}"
                ).fetchone()
                tot_cnt, act_cnt = (int(tot_row[0]), int(tot_row[1])) if tot_row else (0, 0)
                if tot_cnt == 0:
                    continue
                for k in levels:
                    hydrated_rows = hydrate_cartesian_cube_query(self.conn, schema_name, stage, num_dims=k, limit=row_limit)
                    headers = tuple([f"Dim {i} ({dims[i - 1]})" for i in range(1, k + 1)] + ["Count", "Active/Unpacked", "Pct"])
                    fmt_rows = [tuple([str(r[i]) for i in range(k)] + [f"{int(r[k]):,}", f"{int(r[k + 1]):,}", f"{float(r[k + 2] or 0.0):.2f}%"]) for r in hydrated_rows]
                    lines = ["=" * 105, f"THEME : {schema_name} | STAGE : {stage} ({k}D Late Cartesian Hydration)", f"TOTAL : {tot_cnt:,} rows (Unpacked / Active: {act_cnt:,})", "=" * 105, "", format_ascii_table(headers, fmt_rows), ""]
                    write_report_txt(out_dir / f"{k}d" / f"{schema_name}_{stage}.txt", lines, len(fmt_rows), out_dir)

    def _reduce_analytical_stages(self, out_dir: Path, resolution: int) -> None:
        render_super_entity_report(self.conn, out_dir, resolution)
        dims_51 = get_stage_cube_dimensions(self.config, "build_context_store_res10")
        dims_52 = get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")
        n51, n52 = max(1, min(5, len(dims_51))), max(1, min(5, len(dims_52)))
        h51 = tuple([f"Dim {i} ({dims_51[i - 1]})" for i in range(1, n51 + 1)] + ["Res 10 Cells", "Eligible Res 11", "Pct"])
        h52 = tuple([f"Dim {i} ({dims_52[i - 1]})" for i in range(1, n52 + 1)] + ["Res 11 Cells", "Parent Res 10", "Pct"])
        for stg_id, num_d, lim, r_filter, title, col_headers in [
            ("build_division_store", 3, 250, resolution, f"STAGE : build_division_store (Res {resolution} — 3D Late Cartesian Hydration: Level x Subtype x Name)", ("Hierarchy Level", "Subtype", "Division Name (FR/NL)", "H3 Cells", "Unique Divisions", "Pct")),
            ("build_feature_store", 4, 250, resolution, f"STAGE : build_feature_store (Res {resolution} — 4D Late Cartesian Hydration)", ("Theme", "Type", "Primary Cat", "Secondary Cat", "Fragments", "Unique Entities", "Pct")),
            ("build_isochrone_origins", 3, None, None, "STAGE : build_isochrone_origins (3D Late Cartesian Hydration: Res x Domain x Infra)", ("Resolution", "Domain", "Infra Type", "Hits", "Unique Origins", "Pct")),
            ("topology_face_to_face", 5, 250, resolution, "STAGE : topology_face_to_face (5D Late Cartesian Hydration: Subtype x Class x Road x Pass x Corner)", ("Subtype", "Class", "Facing Road", "Best Pass", "Facing Count", "Buildings", "Active", "Pct")),
            ("build_context_store_res10", n51, 250, 10, f"STAGE : build_context_store_res10 ({n51}D Late Cartesian Hydration)", h51),
            ("build_wide_feature_table_res11", n52, 250, 11, f"STAGE : build_wide_feature_table_res11 ({n52}D Late Cartesian Hydration)", h52),
        ]:
            h_rows = hydrate_cartesian_cube_query(self.conn, stg_id, stg_id, num_dims=num_d, limit=lim, h3_res=r_filter)
            if h_rows:
                fmt: List[Tuple[str, ...]] = [tuple([str(r[i]) for i in range(num_d)] + [f"{int(r[num_d]):,}", f"{int(r[num_d + 1]):,}", f"{float(r[num_d + 2] or 0.0):.2f}%"]) for r in h_rows]
                write_report_txt(out_dir / f"report_{stg_id}.txt", ["=" * 110, title, "=" * 110, "", format_ascii_table(col_headers, fmt), ""], len(fmt), out_dir)

        iso_rows = self.conn.execute(f"SELECT stage_id, dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour, dim_3 AS is_island, SUM(n_obs)::BIGINT, SUM(n_active)::BIGINT, COALESCE(list_aggr(flatten(list(val_list)), 'min'), 0)::BIGINT, ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'avg'), 0.0), 1), ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'median'), 0.0), 1), COALESCE(list_aggr(flatten(list(val_list)), 'max'), 0)::BIGINT FROM v_cube WHERE report_id IN ('build_isochrones', 'polyfill_isochrones', 'smooth_isochrones') AND h3_res = {resolution} GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4").fetchall()
        if iso_rows:
            fmt_iso: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2])}m", str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in iso_rows]
            write_report_txt(out_dir / f"report_isochrones_res{resolution}.txt", ["=" * 115, f"STAGES : build_isochrones, polyfill_isochrones & smooth_isochrones (Res {resolution})", "=" * 115, "", format_ascii_table(("Stage", "Costing", "Contour", "Island", "Origins", "Active/Cells", "Min Cells", "Avg Cells", "Med Cells", "Max Cells"), fmt_iso), ""], len(fmt_iso), out_dir)

        metrics_sql = Path("core/sql/reduce_res8_stage_metrics.sql").read_text(encoding="utf-8").format(resolution=resolution)
        metrics_rows = self.conn.execute(metrics_sql).fetchall()
        if metrics_rows:
            fmt_m: List[Tuple[str, ...]] = [(str(r[0]), f"{int(r[1])}m", str(r[2]), str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in metrics_rows]
            write_report_txt(out_dir / "report_compute_metrics.txt", ["=" * 115, "STAGE : compute_metrics (4D Late Cartesian Hydration: Costing x Contour x Domain x Category)", "=" * 115, "", format_ascii_table(("Costing", "Contour", "Domain", "Category", "Origins", "Origins > 0", "Min", "Avg", "Med", "Max"), fmt_m), ""], len(fmt_m), out_dir)
            
    def process_reports(
        self, cube_path: Path, out_dir: Path, resolution: Optional[int] = None,
        cell_filter: Optional[List[int]] = None, output_table_name: Optional[str] = None, export_ascii: bool = True
    ) -> int:
        active_res = int(resolution) if resolution is not None else int(self.config["global.active_h3_resolution"])
        out_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        where_cell = f"WHERE macro_cell_res8 IN ({', '.join(str(c) for c in cell_filter)})" if cell_filter else ""
        cube_cols = self.get_relation_columns(f"read_parquet('{cube_path.as_posix()}')")
        proj_sql = "*" if "h3_res" in cube_cols else f"*, {active_res}::INTEGER AS h3_res, macro_cell_res8::BIGINT AS h3_cell"
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT {proj_sql} FROM read_parquet('{cube_path.as_posix()}') {where_cell}")
        if output_table_name:
            self.build_reduced_datamart_table(output_table_name)
        if export_ascii:
            self._reduce_cube_overview(out_dir, active_res)
            self._reduce_thematic_reports(out_dir, get_theme_dimensions(self.config))
            self._reduce_analytical_stages(out_dir, active_res)
        log_perf(f"1. Reduce Phase Late Cartesian Hydrated Reports (Res {active_res})", t0, f"reduce_res8_reports_res{active_res}", conn=self.conn)
        return len(list(out_dir.rglob("*.txt")))