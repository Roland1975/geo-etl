# core/mixins/reduce_res8_reports/mixin_reduce_analytical.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_reduce_reports import (
    hydrate_cartesian_cube_query,
    render_super_entity_report,
    write_report_txt,
)
from core.utils.utils_stats import (
    format_ascii_table,
    get_stage_cube_dimensions,
)


class ReduceAnalyticalRendererMixin:
    """[TOOL-STATS-01], [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Renders analytical stage ASCII reports for Stage 99."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _reduce_analytical_stages(self, out_dir: Path, resolution: int) -> None:
        stage_lim = int(self.config["reduce_res8_reports.default_stage_report_limit"])
        render_super_entity_report(self.conn, out_dir, resolution, report_limit=stage_lim)
        dims_51 = get_stage_cube_dimensions(self.config, "build_context_store_res10")
        dims_52 = get_stage_cube_dimensions(self.config, "build_wide_feature_table_res11")
        n51, n52 = max(1, min(5, len(dims_51))), max(1, min(5, len(dims_52)))
        h51 = tuple([f"Dim {i} ({dims_51[i - 1]})" for i in range(1, n51 + 1)] + ["Res 10 Cells", "Eligible Res 11", "Pct"])
        h52 = tuple([f"Dim {i} ({dims_52[i - 1]})" for i in range(1, n52 + 1)] + ["Res 11 Cells", "Parent Res 10", "Pct"])
        for stg_id, num_d, lim, r_filter, title, col_headers in [
            ("build_division_store", 3, stage_lim, resolution, f"STAGE : build_division_store (Res {resolution} — 3D Late Cartesian Hydration: Level x Subtype x Name)", ("Hierarchy Level", "Subtype", "Division Name (FR/NL)", "H3 Cells", "Unique Divisions", "Pct")),
            ("build_feature_store", 4, stage_lim, resolution, f"STAGE : build_feature_store (Res {resolution} — 4D Late Cartesian Hydration)", ("Theme", "Type", "Primary Cat", "Secondary Cat", "Fragments", "Unique Entities", "Pct")),
            ("build_isochrone_origins", 3, None, None, "STAGE : build_isochrone_origins (3D Late Cartesian Hydration: Res x Domain x Infra)", ("Resolution", "Domain", "Infra Type", "Hits", "Unique Origins", "Pct")),
            ("topology_face_to_face", 5, stage_lim, resolution, "STAGE : topology_face_to_face (5D Late Cartesian Hydration: Subtype x Class x Road x Pass x Corner)", ("Subtype", "Class", "Facing Road", "Best Pass", "Facing Count", "Buildings", "Active", "Pct")),
            ("build_context_store_res10", n51, stage_lim, 10, f"STAGE : build_context_store_res10 ({n51}D Late Cartesian Hydration)", h51),
            ("build_wide_feature_table_res11", n52, stage_lim, 11, f"STAGE : build_wide_feature_table_res11 ({n52}D Late Cartesian Hydration)", h52),
        ]:
            h_rows = hydrate_cartesian_cube_query(self.conn, stg_id, stg_id, num_dims=num_d, limit=lim, h3_res=r_filter)
            if h_rows:
                fmt: List[Tuple[str, ...]] = [tuple([str(r[i]) for i in range(num_d)] + [f"{int(r[num_d]):,}", f"{int(r[num_d + 1]):,}", f"{float(r[num_d + 2] or 0.0):.2f}%"]) for r in h_rows]
                write_report_txt(out_dir / f"report_{stg_id}.txt", ["=" * 110, title, "=" * 110, "", format_ascii_table(col_headers, fmt), ""], len(fmt), out_dir)

        iso_rows = self.conn.execute(
            f"SELECT stage_id, dim_1 AS costing, CAST(dim_2 AS INTEGER) AS contour, dim_3 AS is_island, "
            f"SUM(n_obs)::BIGINT, SUM(n_active)::BIGINT, COALESCE(list_aggr(flatten(list(val_list)), 'min'), 0)::BIGINT, "
            f"ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'avg'), 0.0), 1), "
            f"ROUND(COALESCE(list_aggr(flatten(list(val_list)), 'median'), 0.0), 1), "
            f"COALESCE(list_aggr(flatten(list(val_list)), 'max'), 0)::BIGINT "
            f"FROM v_cube WHERE report_id IN ('build_isochrones', 'polyfill_isochrones', 'smooth_isochrones') "
            f"AND h3_res = {resolution} GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4"
        ).fetchall()
        if iso_rows:
            fmt_iso: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2])}m", str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in iso_rows]
            write_report_txt(
                out_dir / f"report_isochrones_res{resolution}.txt",
                ["=" * 115, f"STAGES : build_isochrones, polyfill_isochrones & smooth_isochrones (Res {resolution})", "=" * 115, "", format_ascii_table(("Stage", "Costing", "Contour", "Island", "Origins", "Active/Cells", "Min Cells", "Avg Cells", "Med Cells", "Max Cells"), fmt_iso), ""],
                len(fmt_iso), out_dir,
            )

        metrics_sql = Path("core/sql/reduce_res8_stage_metrics.sql").read_text(encoding="utf-8").format(resolution=resolution)
        metrics_rows = self.conn.execute(metrics_sql).fetchall()
        if metrics_rows:
            fmt_m: List[Tuple[str, ...]] = [(str(r[0]), f"{int(r[1])}m", str(r[2]), str(r[3]), f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]), str(r[7]), str(r[8]), str(r[9])) for r in metrics_rows]
            write_report_txt(
                out_dir / "report_compute_metrics.txt",
                ["=" * 115, "STAGE : compute_metrics (4D Late Cartesian Hydration: Costing x Contour x Domain x Category)", "=" * 115, "", format_ascii_table(("Costing", "Contour", "Domain", "Category", "Origins", "Origins > 0", "Min", "Avg", "Med", "Max"), fmt_m), ""],
                len(fmt_m), out_dir,
            )