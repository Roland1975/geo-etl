# core/mixins/reduce_res8_reports/mixin_reduce_renderers.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List
import duckdb

from core.mixins.reduce_res8_reports.mixin_reduce_analytical import (
    ReduceAnalyticalRendererMixin,
)
from core.utils.utils_reduce_reports import (
    hydrate_cartesian_cube_query,
    resolve_target_res_filter,
    write_report_txt,
)
from core.utils.utils_stats import ENTITY_STAGES, format_ascii_table


class ReduceReportRendererMixin(ReduceAnalyticalRendererMixin):
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] ASCII report rendering mixin for Res8ReportsReduceProcessor[cite: 1]."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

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
        headers = (
            "H3 Res 8 Cell", "Reports", "Entity Store", "Clipped Store", "Filtered Store",
            "Division Store", "SuperEntity", "Feature Store", "Context Res 10", "Wide Res 11",
        )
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