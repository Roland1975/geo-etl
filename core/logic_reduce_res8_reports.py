# core/logic_reduce_res8_reports.py
# VERSION ID: 03

import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.utils_execution import log_perf
from core.utils_stats import (
    ENTITY_STAGES,
    format_ascii_table,
    get_stage_cube_dimensions,
    get_theme_dimensions,
)

logger = logging.getLogger(__name__)


def hydrate_cartesian_cube_query(
    conn: duckdb.DuckDBPyConnection,
    report_id: str,
    stage_id: str,
    num_dims: int = 2,
    limit: Optional[int] = None
) -> List[Tuple[Any, ...]]:
    """
    [TOOL-STATS-01] Executes Late Cartesian Hydration (CROSS JOIN across the active domains of dim_1..dim_K)
    over the pre-aggregated sparse Res 8 cube, padding missing combinations with 0::BIGINT.
    """
    k = max(1, min(5, num_dims))
    dim_cols = [f"dim_{i}" for i in range(1, k + 1)]
    domain_ctes = [
        f"dom_{i} AS (SELECT DISTINCT dim_{i} FROM v_cube WHERE report_id = '{report_id}' AND stage_id = '{stage_id}')"
        for i in range(1, k + 1)
    ]
    cross_joins = " CROSS JOIN ".join([f"dom_{i}" for i in range(1, k + 1)])
    grid_cols = ", ".join([f"dom_{i}.dim_{i}" for i in range(1, k + 1)])
    join_cond = " AND ".join([f"g.dim_{i} = a.dim_{i}" for i in range(1, k + 1)])
    select_dims = ", ".join([f"g.dim_{i}" for i in range(1, k + 1)])
    group_indices = ", ".join(str(i) for i in range(1, k + 1))
    order_dims = ", ".join([f"g.dim_{i} ASC" for i in range(1, k + 1)])
    limit_sql = f"LIMIT {limit}" if limit else ""

    sql = f"""
        WITH {", ".join(domain_ctes)},
        cartesian_grid AS (
            SELECT {grid_cols} FROM {cross_joins}
        ),
        sparse_agg AS (
            SELECT {", ".join(dim_cols)}, SUM(n_obs)::BIGINT AS cnt, SUM(n_active)::BIGINT AS act
            FROM v_cube WHERE report_id = '{report_id}' AND stage_id = '{stage_id}'
            GROUP BY {group_indices}
        )
        SELECT
            {select_dims},
            COALESCE(a.cnt, 0::BIGINT) AS cnt,
            COALESCE(a.act, 0::BIGINT) AS act,
            ROUND(COALESCE(a.cnt, 0) * 100.0 / NULLIF(SUM(COALESCE(a.cnt, 0)) OVER (), 0), 2) AS pct
        FROM cartesian_grid g
        LEFT JOIN sparse_agg a ON {join_cond}
        ORDER BY cnt DESC, {order_dims}
        {limit_sql}
    """
    return conn.execute(sql).fetchall()


class Res8ReportsReduceProcessor(BaseProcessor):
    """
    [TOOL-STATS-01] & [GLOBAL-ARC-31] Reduce Phase: Late Cartesian Hydration & ASCII Reports Processor
    inheriting BaseProcessor.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _reduce_cube_overview(self, out_dir: Path, resolution: int) -> None:
        rows = self.conn.execute("""
            SELECT
                CASE WHEN macro_cell_res8 = 0 THEN '0 (Out-of-TOI)' ELSE printf('%x', macro_cell_res8) END AS cell_hex,
                COUNT(DISTINCT report_id) AS reports_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '10_build_entity_store') AS s10_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '11_build_entity_clipped_store') AS s11_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '12_filter_entity_store') AS s12_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '20_build_feature_store') AS s20_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '51_build_context_store_res10') AS s51_cnt,
                SUM(n_obs) FILTER (WHERE stage_id = '52_build_wide_feature_table_res11') AS s52_cnt
            FROM v_cube GROUP BY macro_cell_res8
            ORDER BY CASE WHEN macro_cell_res8 = 0 THEN 1 ELSE 0 END ASC, macro_cell_res8 ASC
        """).fetchall()

        lines = [
            "=" * 125,
            f"MAP-REDUCE CUBE SUMMARY — ATOMIC DATA MARTS (Res {resolution})",
            "=" * 125,
            "",
            format_ascii_table(
                (
                    "H3 Res 8 Cell", "Reports", "Stage 10 Entities", "Stage 11 Clipped",
                    "Stage 12 Filtered", "Stage 20 Feature Store", "Stage 51 Res 10", "Stage 52 Res 11"
                ),
                [
                    (
                        str(r[0]), str(int(r[1] or 0)), f"{int(r[2] or 0):,}",
                        f"{int(r[3] or 0):,}", f"{int(r[4] or 0):,}", f"{int(r[5] or 0):,}",
                        f"{int(r[6] or 0):,}", f"{int(r[7] or 0):,}"
                    )
                    for r in rows
                ],
            ),
            "",
        ]
        (out_dir / f"00_datamart_res8_cube_summary_res{resolution}.txt").write_text("\n".join(lines), encoding="utf-8")

    def _reduce_thematic_reports(self, out_dir: Path, theme_dims: Dict[str, List[str]]) -> None:
        for schema_name, dims in theme_dims.items():
            num_dims = max(1, min(5, len(dims)))
            row_limit = 100 if schema_name == "addresses_address" else None

            for stage in ENTITY_STAGES:
                tot_row = self.conn.execute(f"""
                    SELECT COALESCE(SUM(n_obs), 0)::BIGINT, COALESCE(SUM(n_active), 0)::BIGINT
                    FROM v_cube WHERE report_id = '{schema_name}' AND stage_id = '{stage}'
                """).fetchone()
                tot_cnt = int(tot_row[0]) if tot_row else 0
                act_cnt = int(tot_row[1]) if tot_row else 0
                if tot_cnt == 0:
                    continue

                hydrated_rows = hydrate_cartesian_cube_query(self.conn, schema_name, stage, num_dims=num_dims, limit=row_limit)
                headers = tuple([f"Dim {i} ({dims[i - 1]})" for i in range(1, num_dims + 1)] + ["Count", "Active/Unpacked", "Pct"])
                formatted_rows = [
                    tuple([str(r[i]) for i in range(num_dims)] + [f"{int(r[num_dims]):,}", f"{int(r[num_dims + 1]):,}", f"{float(r[num_dims + 2] or 0.0):.2f}%"])
                    for r in hydrated_rows
                ]

                lines = [
                    "=" * 105,
                    f"THEME : {schema_name} | STAGE : {stage} (Late Cartesian Hydration across {num_dims} INI Dimensions)",
                    f"TOTAL : {tot_cnt:,} rows (Unpacked / Active: {act_cnt:,})",
                    "=" * 105,
                    "",
                    format_ascii_table(headers, formatted_rows),
                    "",
                ]
                (out_dir / f"{schema_name}_{stage}.txt").write_text("\n".join(lines), encoding="utf-8")

    def _reduce_analytical_stages(self, out_dir: Path, resolution: int) -> None:
        dims_51 = get_stage_cube_dimensions(self.config, "build_context_store_res10")
        dims_52 = get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")
        n51 = max(1, min(5, len(dims_51)))
        n52 = max(1, min(5, len(dims_52)))
        h51 = tuple([f"Dim {i} ({dims_51[i - 1]})" for i in range(1, n51 + 1)] + ["Res 10 Cells", "Eligible Res 11", "Pct"])
        h52 = tuple([f"Dim {i} ({dims_52[i - 1]})" for i in range(1, n52 + 1)] + ["Res 11 Cells", "Parent Res 10", "Pct"])

        for rpt_id, stg_id, num_d, lim, fname, title, col_headers in [
            ("stage_20", "20_build_feature_store", 4, 250, f"stage_20_build_feature_store_res{resolution}.txt", f"STAGE [20] : build_feature_store (Res {resolution} — 4D Late Cartesian Hydration)", ("Theme", "Type", "Primary Cat", "Secondary Cat", "Fragments", "Unique Entities", "Pct")),
            ("stage_30", "30_build_isochrone_origins", 3, None, "stage_30_build_isochrone_origins.txt", "STAGE [30] : build_isochrone_origins (3D Late Cartesian Hydration: Res x Domain x Infra)", ("Resolution", "Domain", "Infra Type", "Hits", "Unique Origins", "Pct")),
            ("stage_50", "50_topology_face_to_face", 5, 250, "stage_50_topology_face_to_face.txt", "STAGE [50] : topology_face_to_face (5D Late Cartesian Hydration: Subtype x Class x Road x Pass x Corner)", ("Subtype", "Class", "Facing Road", "Best Pass", "Facing Count", "Buildings", "Active", "Pct")),
            ("stage_51", "51_build_context_store_res10", n51, 250, "stage_51_build_context_store_res10.txt", f"STAGE [51] : build_context_store_res10 ({n51}D Late Cartesian Hydration)", h51),
            ("stage_52", "52_build_wide_feature_table_res11", n52, 250, "stage_52_build_wide_feature_table_res11.txt", f"STAGE [52] : build_wide_feature_table_res11 ({n52}D Late Cartesian Hydration)", h52),
        ]:
            h_rows = hydrate_cartesian_cube_query(self.conn, rpt_id, stg_id, num_dims=num_d, limit=lim)
            if h_rows:
                fmt = [tuple([str(r[i]) for i in range(num_d)] + [f"{int(r[num_d]):,}", f"{int(r[num_d + 1]):,}", f"{float(r[num_d + 2] or 0.0):.2f}%"]) for r in h_rows]
                (out_dir / fname).write_text("\n".join(["=" * 110, title, "=" * 110, "", format_ascii_table(col_headers, fmt), ""]), encoding="utf-8")

        iso_rows = self.conn.execute("""
            SELECT stage_id, dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour, dim_3 AS is_island,
                   SUM(n_obs)::BIGINT AS origs, SUM(n_active)::BIGINT AS act,
                   COALESCE(list_aggr(flatten(list(val_list)), 'min'), 0)::BIGINT,
                   ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'avg'), 0.0), 1),
                   ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'median'), 0.0), 1),
                   COALESCE(list_aggr(flatten(list(val_list)), 'max'), 0)::BIGINT
            FROM v_cube WHERE report_id IN ('stage_31', 'stage_32')
            GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4
        """).fetchall()
        if iso_rows:
            (out_dir / f"stage_31_32_isochrones_res{resolution}.txt").write_text("\n".join([
                "=" * 115, f"STAGES [31 & 32] : build_isochrones & polyfill_isochrones (Res {resolution})", "=" * 115, "",
                format_ascii_table(
                    ("Stage", "Costing", "Contour", "Island", "Origins", "Active/Cells", "Min Cells", "Avg Cells", "Med Cells", "Max Cells"),
                    [(str(r[0]), str(r[1]), f"{int(r[2])}m", str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in iso_rows]
                ), ""
            ]), encoding="utf-8")

        s41_rows = self.conn.execute("""
            WITH dom_profile AS (
                SELECT DISTINCT dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour
                FROM v_cube WHERE report_id = 'stage_41' AND stage_id = '41_assemble_metrics'
            ),
            dom_metric AS (
                SELECT DISTINCT dim_3 AS metric_domain, dim_4 AS metric_category
                FROM v_cube WHERE report_id = 'stage_41' AND stage_id = '41_assemble_metrics'
            ),
            grid AS (
                SELECT p.costing, p.contour, m.metric_domain, m.metric_category
                FROM dom_profile p CROSS JOIN dom_metric m
            ),
            agg AS (
                SELECT dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour, dim_3 AS metric_domain, dim_4 AS metric_category,
                       SUM(n_obs)::BIGINT AS total_origins, SUM(n_active)::BIGINT AS active_origins, flatten(list(val_list)) AS vals
                FROM v_cube WHERE report_id = 'stage_41' AND stage_id = '41_assemble_metrics'
                GROUP BY 1, 2, 3, 4
            )
            SELECT g.costing, g.contour, g.metric_domain, g.metric_category,
                   COALESCE(a.total_origins, 0::BIGINT), COALESCE(a.active_origins, 0::BIGINT),
                   COALESCE(list_aggr(a.vals, 'min'), 0)::BIGINT, ROUND(COALESCE(list_aggr(a.vals, 'avg'), 0.0), 1),
                   ROUND(COALESCE(list_aggr(a.vals, 'median'), 0.0), 1), COALESCE(list_aggr(a.vals, 'max'), 0)::BIGINT
            FROM grid g
            LEFT JOIN agg a
              ON g.costing = a.costing AND g.contour = a.contour
             AND g.metric_domain = a.metric_domain AND g.metric_category = a.metric_category
            ORDER BY g.costing ASC, g.contour ASC, g.metric_domain ASC, g.metric_category ASC
        """).fetchall()
        if s41_rows:
            (out_dir / "stage_41_assemble_metrics.txt").write_text("\n".join([
                "=" * 115, "STAGE [41] : assemble_metrics (4D Late Cartesian Hydration: Costing x Contour x Domain x Category)", "=" * 115, "",
                format_ascii_table(
                    ("Costing", "Contour", "Domain", "Category", "Origins", "Origins > 0", "Min", "Avg", "Med", "Max"),
                    [(str(r[0]), f"{int(r[1])}m", str(r[2]), str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in s41_rows]
                ), ""
            ]), encoding="utf-8")

    def process_reports(
        self,
        cube_path: Path,
        out_dir: Path,
        resolution: Optional[int] = None,
        cell_filter: Optional[List[int]] = None
    ) -> int:
        active_res = int(resolution) if resolution is not None else int(self.config["global.active_h3_resolution"])
        out_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        where_cell = f"WHERE macro_cell_res8 IN ({', '.join(str(c) for c in cell_filter)})" if cell_filter else ""
        self.conn.execute(f"""
            CREATE OR REPLACE TEMP VIEW v_cube AS
            SELECT * FROM read_parquet('{cube_path.as_posix()}')
            {where_cell}
        """)
        self._reduce_cube_overview(out_dir, active_res)
        self._reduce_thematic_reports(out_dir, get_theme_dimensions(self.config))
        self._reduce_analytical_stages(out_dir, active_res)
        log_perf(f"1. Reduce Phase Late Cartesian Hydrated Reports (Res {active_res})", t0, f"reduce_res8_reports_res{active_res}", conn=self.conn)
        return len(list(out_dir.glob("*.txt")))