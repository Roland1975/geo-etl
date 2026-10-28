# core/logic_reduce_res8_reports.py
# VERSION ID: 20

import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.utils_execution import log_perf
from core.utils_stats import (
    ENTITY_STAGE_IDS,
    ENTITY_STAGES,
    REDUCED_DATAMART_SQL,
    SUPER_ENTITY_ANOMALY_TYPES,
    format_ascii_table,
    get_stage_cube_dimensions,
    get_theme_dimensions,
)

logger = logging.getLogger(__name__)


def _resolve_target_res_filter(conn: duckdb.DuckDBPyConnection, report_id: str, stage_id: str, h3_res: Optional[int] = None) -> str:
    if report_id == "build_isochrone_origins" and h3_res is None:
        return ""
    try:
        cols = [str(r[0]) for r in conn.execute("DESCRIBE v_cube").fetchall()]
    except duckdb.Error:
        return ""
    if "h3_res" not in cols:
        return ""
    if h3_res is not None:
        return f" AND h3_res = {int(h3_res)}"
    return (
        f" AND h3_res = (SELECT h3_res FROM v_cube WHERE report_id = '{report_id}' AND stage_id = '{stage_id}' "
        f"AND COALESCE(section_id, 'multi_dim') = 'multi_dim' ORDER BY CASE WHEN h3_cell > 0 THEN 0 ELSE 1 END ASC, h3_res DESC LIMIT 1)"
    )


def hydrate_cartesian_cube_query(
    conn: duckdb.DuckDBPyConnection,
    report_id: str,
    stage_id: str,
    num_dims: int = 2,
    limit: Optional[int] = None,
    h3_res: Optional[int] = None
) -> List[Tuple[Any, ...]]:
    """[TOOL-STATS-01] Late Cartesian Hydration (CROSS JOIN on active domains) with (dim_1, dim_2) locking."""
    nd = max(1, min(5, num_dims))
    rng = range(1, nd + 1)
    res_flt = _resolve_target_res_filter(conn, report_id, stage_id, h3_res)
    base_where = f"WHERE report_id = '{report_id}' AND stage_id = '{stage_id}' AND COALESCE(section_id, 'multi_dim') = 'multi_dim'{res_flt}"
    if (stage_id in ENTITY_STAGE_IDS or stage_id == "build_super_entity_store") and nd >= 3:
        ctes = ", ".join(
            [f"dom_1_2 AS (SELECT DISTINCT dim_1, dim_2 FROM v_cube {base_where})"]
            + [f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube {base_where})" for i in range(3, nd + 1)]
        )
        grid_sel = "dom_1_2.dim_1, dom_1_2.dim_2, " + ", ".join(f"dom_{i}.dim_{i}" for i in range(3, nd + 1))
        grid_from = " CROSS JOIN ".join(["dom_1_2"] + [f"dom_{i}" for i in range(3, nd + 1)])
    else:
        ctes = ", ".join(f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube {base_where})" for i in rng)
        grid_sel = ", ".join(f"dom_{i}.dim_{i}" for i in rng)
        grid_from = " CROSS JOIN ".join(f"dom_{i}" for i in rng)

    if report_id == "topology_face_to_face" and nd >= 5:
        topo_where = (
            "WHERE (g.dim_3 = 'ISOLATED' AND g.dim_4 = 'NONE' AND g.dim_5 = '0') "
            "OR (g.dim_3 != 'ISOLATED' AND g.dim_4 != 'NONE' AND g.dim_5 != '0')"
        )
    elif report_id in ("build_division_store", "build_super_entity_store"):
        topo_where = "WHERE COALESCE(a.cnt, 0) > 0"
    else:
        topo_where = ""
    return conn.execute(f"""
        WITH {ctes},
        cartesian_grid AS (SELECT {grid_sel} FROM {grid_from}),
        sparse_agg AS (
            SELECT {", ".join(f"dim_{i}" for i in rng)}, SUM(n_obs)::BIGINT AS cnt, SUM(n_active)::BIGINT AS act
            FROM v_cube {base_where} GROUP BY {", ".join(str(i) for i in rng)}
        )
        SELECT {", ".join(f"g.dim_{i}" for i in rng)}, COALESCE(a.cnt, 0::BIGINT) AS cnt, COALESCE(a.act, 0::BIGINT) AS act,
               ROUND(COALESCE(a.cnt, 0) * 100.0 / NULLIF(SUM(COALESCE(a.cnt, 0)) OVER (), 0), 2) AS pct
        FROM cartesian_grid g LEFT JOIN sparse_agg a ON {" AND ".join(f"g.dim_{i} = a.dim_{i}" for i in rng)}
        {topo_where} ORDER BY cnt DESC, {", ".join(f"g.dim_{i} ASC" for i in rng)} {f"LIMIT {limit}" if limit else ""}
    """).fetchall()


class Res8ReportsReduceProcessor(BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Reduce Phase: Late Cartesian Hydration, Pre-Aggregated OLAP Parquet Data Mart
    & Multi-Level Progressive ASCII Reports Processor inheriting BaseProcessor[cite: 1].
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    @staticmethod
    def _write_report_txt(out_path: Path, lines: List[str], row_count: int, base_dir: Optional[Path] = None) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n".join(lines), encoding="utf-8")
        rel_label = out_path.relative_to(base_dir).as_posix() if (base_dir and out_path.is_relative_to(base_dir)) else out_path.name
        logger.info(f"   -> Generated ASCII Report: \033[1;96m{rel_label}\033[0m (\033[1;92m{row_count}\033[0m table rows / {len(lines)} lines).")

    def build_reduced_datamart_table(self, output_table_name: str) -> None:
        self.conn.execute(f"CREATE OR REPLACE TABLE {output_table_name} AS {REDUCED_DATAMART_SQL}")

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
        self._write_report_txt(out_dir / f"00_datamart_res8_cube_summary_res{resolution}.txt", lines, len(fmt_rows), out_dir)

    def _reduce_thematic_reports(self, out_dir: Path, theme_dims: Dict[str, List[str]]) -> None:
        addr_limit = int(self.config["reduce_res8_reports.addresses_report_limit"])
        for schema_name, dims in theme_dims.items():
            max_dims = max(1, min(5, len(dims)))
            levels = list(range(2, max_dims + 1)) if max_dims >= 2 else [1]
            row_limit = addr_limit if schema_name == "addresses_address" else None
            for stage in ENTITY_STAGES:
                res_flt = _resolve_target_res_filter(self.conn, schema_name, stage)
                tot_row = self.conn.execute(f"SELECT COALESCE(SUM(n_obs), 0)::BIGINT, COALESCE(SUM(n_active), 0)::BIGINT FROM v_cube WHERE report_id = '{schema_name}' AND stage_id = '{stage}' AND COALESCE(section_id, 'multi_dim') = 'multi_dim'{res_flt}").fetchone()
                tot_cnt, act_cnt = (int(tot_row[0]), int(tot_row[1])) if tot_row else (0, 0)
                if tot_cnt == 0:
                    continue
                for k in levels:
                    hydrated_rows = hydrate_cartesian_cube_query(self.conn, schema_name, stage, num_dims=k, limit=row_limit)
                    headers = tuple([f"Dim {i} ({dims[i - 1]})" for i in range(1, k + 1)] + ["Count", "Active/Unpacked", "Pct"])
                    fmt_rows = [tuple([str(r[i]) for i in range(k)] + [f"{int(r[k]):,}", f"{int(r[k + 1]):,}", f"{float(r[k + 2] or 0.0):.2f}%"]) for r in hydrated_rows]
                    lines = ["=" * 105, f"THEME : {schema_name} | STAGE : {stage} ({k}D Late Cartesian Hydration)", f"TOTAL : {tot_cnt:,} rows (Unpacked / Active: {act_cnt:,})", "=" * 105, "", format_ascii_table(headers, fmt_rows), ""]
                    self._write_report_txt(out_dir / f"{k}d" / f"{schema_name}_{stage}.txt", lines, len(fmt_rows), out_dir)

    def _reduce_super_entity_report(self, out_dir: Path, resolution: int) -> None:
        h_rows = hydrate_cartesian_cube_query(self.conn, "build_super_entity_store", "build_super_entity_store", num_dims=5, limit=250, h3_res=resolution)
        if not h_rows:
            return
        t1_fmt: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), f"{int(r[5]):,}", f"{int(r[6]):,}", f"{float(r[7] or 0.0):.2f}%") for r in h_rows]
        dist_rows = self.conn.execute(Path("core/sql/reduce_res8_super_entity_stats.sql").read_text(encoding="utf-8").format(resolution=resolution)).fetchall()
        t2_fmt: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2]):,}", *[f"{float(r[i] or 0.0):.2f}" for i in range(3, 8)], *[f"{float(r[i] or 0.0):.1f}" for i in range(8, 12)]) for r in dist_rows]
        anom_map = {str(r[0]): int(r[1]) for r in self.conn.execute(f"SELECT dim_1, SUM(n_obs)::BIGINT FROM v_cube WHERE report_id = 'build_super_entity_store' AND section_id = 'empty_shell_anomalies' AND h3_res = {resolution} GROUP BY 1").fetchall()}
        t3_fmt: List[Tuple[str, ...]] = [(a_type, f"{anom_map.get(a_type, 0):,}", "OK" if anom_map.get(a_type, 0) == 0 else "WARN") for a_type in SUPER_ENTITY_ANOMALY_TYPES]
        lines = [
            "=" * 115, f"STAGE : build_super_entity_store (Res {resolution} — 5D SuperPOI Matching, Score/Distance Stats & Empty-Shell Audit)", "=" * 115,
            "", "--- TABLE 1: 5D MATCHING & ORPHAN MATRIX ---", format_ascii_table(("Entity Role", "Primary Cat", "Host Target", "Match Pass", "Division", "Entities", "Matched", "Pct"), t1_fmt),
            "", "--- TABLE 2: SEMANTIC SCORE & SPATIAL DISTANCE DISTRIBUTION ---", format_ascii_table(("Entity Role", "Match Pass", "Count", "Score Min", "Score Avg", "Score Std", "Score Med", "Score Max", "Dist Min(m)", "Dist Avg(m)", "Dist Med(m)", "Dist Max(m)"), t2_fmt),
            "", "--- TABLE 3: ANTI-EMPTY-SHELL HEALTH CHECK ---", format_ascii_table(("Anomaly Type", "Affected Entities", "Status"), t3_fmt), ""
        ]
        self._write_report_txt(out_dir / "report_build_super_entity_store.txt", lines, len(t1_fmt) + len(t2_fmt) + len(t3_fmt), out_dir)

    def _reduce_analytical_stages(self, out_dir: Path, resolution: int) -> None:
        self._reduce_super_entity_report(out_dir, resolution)
        dims_51, dims_52 = get_stage_cube_dimensions(self.config, "build_context_store_res10"), get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")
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
                self._write_report_txt(out_dir / f"report_{stg_id}.txt", ["=" * 110, title, "=" * 110, "", format_ascii_table(col_headers, fmt), ""], len(fmt), out_dir)

        iso_rows = self.conn.execute(f"SELECT stage_id, dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour, dim_3 AS is_island, SUM(n_obs)::BIGINT, SUM(n_active)::BIGINT, COALESCE(list_aggr(flatten(list(val_list)), 'min'), 0)::BIGINT, ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'avg'), 0.0), 1), ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'median'), 0.0), 1), COALESCE(list_aggr(flatten(list(val_list)), 'max'), 0)::BIGINT FROM v_cube WHERE report_id IN ('build_isochrones', 'polyfill_isochrones', 'smooth_isochrones') AND h3_res = {resolution} GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4").fetchall()
        if iso_rows:
            fmt_iso: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2])}m", str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in iso_rows]
            self._write_report_txt(out_dir / f"report_isochrones_res{resolution}.txt", ["=" * 115, f"STAGES : build_isochrones, polyfill_isochrones & smooth_isochrones (Res {resolution})", "=" * 115, "", format_ascii_table(("Stage", "Costing", "Contour", "Island", "Origins", "Active/Cells", "Min Cells", "Avg Cells", "Med Cells", "Max Cells"), fmt_iso), ""], len(fmt_iso), out_dir)

        metrics_sql = Path("core/sql/reduce_res8_stage_metrics.sql").read_text(encoding="utf-8").format(resolution=resolution)
        metrics_rows = self.conn.execute(metrics_sql).fetchall()
        if metrics_rows:
            fmt_m: List[Tuple[str, ...]] = [(str(r[0]), f"{int(r[1])}m", str(r[2]), str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in metrics_rows]
            self._write_report_txt(out_dir / "report_assemble_metrics.txt", ["=" * 115, "STAGE : assemble_metrics (4D Late Cartesian Hydration: Costing x Contour x Domain x Category)", "=" * 115, "", format_ascii_table(("Costing", "Contour", "Domain", "Category", "Origins", "Origins > 0", "Min", "Avg", "Med", "Max"), fmt_m), ""], len(fmt_m), out_dir)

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