# tools/mixins/audit_tripartite/mixin_tripartite_reporter.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.engine import get_duckdb_connection
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_stats import (
    ENTITY_STAGE_IDS,
    format_ascii_table,
    get_theme_dimensions,
    pad_dim_expressions,
    resolve_theme_dim_sql,
)
from tools.export_validate import resolve_validation_run_dir


class TripartiteReporterMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Collects tuple diffs and writes report_tripartite_reconciliation.txt."""

    @staticmethod
    def collect_dim_diff_samples(
        conn: duckdb.DuckDBPyConnection, run_dir: Path, config: Dict[str, Any], active_res: int
    ) -> List[Tuple[str, ...]]:
        diff_rows: List[Tuple[str, ...]] = []
        theme_dims = get_theme_dimensions(config)
        for stage_id in ENTITY_STAGE_IDS:
            s_dir = get_stage_run_dir(config, run_dir, stage_id)
            for schema_key, dims in theme_dims.items():
                pq_file = s_dir / f"{schema_key}.parquet"
                if not pq_file.exists():
                    continue
                pq_expr = f"read_parquet('{pq_file.as_posix()}')"
                cols = [str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {pq_expr}").fetchall()]
                res_t = conn.execute(f"DESCRIBE SELECT misc FROM {pq_expr}").fetchone() if "misc" in cols else None
                s_keys = set(get_top_level_struct_keys(str(res_t[1]))) if res_t else set()
                d_exprs = pad_dim_expressions([resolve_theme_dim_sql(d, s_keys, div_alias="div", root_cols=cols) for d in dims], 5)
                d_sel = ", ".join(f"{e} AS d{i}" for i, e in enumerate(d_exprs, start=1))
                c9_expr = (
                    "COALESCE(NULLIF(h3_cell, 0), h3_res9[1], 0)::BIGINT" if ("h3_cell" in cols and "h3_res9" in cols)
                    else ("COALESCE(h3_cell, 0)::BIGINT" if "h3_cell" in cols else ("COALESCE(h3_res9[1], 0)::BIGINT" if "h3_res9" in cols else f"h3_latlng_to_cell_udf(ST_Y(ST_Centroid(geometry)), ST_X(ST_Centroid(geometry)), {active_res})::BIGINT"))
                )
                deltas = conn.execute(
                    f"WITH c_agg AS (SELECT dim_1 AS d1, dim_2 AS d2, dim_3 AS d3, dim_4 AS d4, SUM(n_obs)::BIGINT AS c_obs FROM v_audit_cube WHERE report_id='{schema_key}' AND stage_id='{stage_id}' AND h3_res={active_res} GROUP BY 1,2,3,4), "
                    f"l_agg AS (SELECT {d_sel}, COUNT(*)::BIGINT AS l_obs FROM (SELECT *, {c9_expr} AS cell_r9 FROM {pq_expr}) src LEFT JOIN tmp_div_commune div ON src.cell_r9 = div.h3_cell GROUP BY 1,2,3,4,5) "
                    f"SELECT COALESCE(c.d1, l.d1), COALESCE(c.d2, l.d2), COALESCE(c.d3, l.d3), COALESCE(c.d4, l.d4), COALESCE(c.c_obs, 0), COALESCE(l.l_obs, 0) "
                    f"FROM c_agg c FULL OUTER JOIN l_agg l ON c.d1=l.d1 AND c.d2=l.d2 AND c.d3=l.d3 AND c.d4=l.d4 WHERE COALESCE(c.c_obs, 0) != COALESCE(l.l_obs, 0) ORDER BY ABS(COALESCE(c.c_obs, 0) - COALESCE(l.l_obs, 0)) DESC LIMIT 8"
                ).fetchall()
                for r in deltas:
                    diff_rows.append((stage_id, schema_key, str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(int(r[4])), str(int(r[5]))))
        return diff_rows

    @classmethod
    def run_tripartite_audit(
        cls: Any,
        run_override: Optional[str] = None,
        res_override: Optional[int] = None,
        runs_base_dir: Path = Path("data/runs"),
        config: Optional[Dict[str, Any]] = None,
        enforce_ok: bool = False,
    ) -> Path:
        from config.settings import load_config
        active_cfg = config if config is not None else load_config()
        active_res = int(res_override) if res_override is not None else int(active_cfg["global.active_h3_resolution"])
        run_dir = resolve_validation_run_dir(run_override, runs_base_dir=runs_base_dir)
        out_dir = get_stage_run_dir(active_cfg, run_dir, "reduce_res8_reports")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "report_tripartite_reconciliation.txt"

        conn = get_duckdb_connection(active_cfg, context_id="audit_tripartite")
        try:
            t1_rows = cls.audit_stage_schema_tripartite(conn, run_dir, active_cfg, active_res)
            t2_rows = cls.collect_dim_diff_samples(conn, run_dir, active_cfg, active_res)
            t3_rows = cls.audit_transit_rail_anomalies(conn, run_dir, active_cfg)
        finally:
            conn.close()

        lines = [
            "=" * 135,
            f"TRIPARTITE RECONCILIATION & TRANSIT RAIL DIAGNOSTIC — RUN: {run_dir.name} (Res {active_res})",
            "=" * 135, "",
            "--- TABLE 1: TRIPARTITE SIGNATURE MATRIX (n_obs, n_active, non_zero_rows) ---",
            format_ascii_table(("Stage ID", "Schema Key", "MART (Stage 99)", "CUBE (Stage 98)", "LIVE 1:1 (h3_cell)", "LIVE QA (unnest)", "Status"), t1_rows), "",
            "--- TABLE 2: TOP DIMENSION TUPLE DELTAS (CUBE vs LIVE 1:1) ---",
            format_ascii_table(("Stage ID", "Schema Key", "Dim 1", "Dim 2", "Dim 3 (has_name)", "Dim 4 (division)", "Cube Obs", "Live Obs"), t2_rows or [("NONE", "-", "-", "-", "-", "-", "0", "0")]), "",
            "--- TABLE 3: TRANSIT ROUTE / RAIL & ENTITY_ID REGEX COLLISION DIAGNOSTIC ---",
            format_ascii_table(("Stage ID", "Schema / Role", "Operator / Cat1", "RouteType / Cat2", "Rows", "Uniq ID", "Regex(+)", "Regex({15})", "Empty H3"), t3_rows or [("NONE", "-", "-", "-", "0", "0", "0", "0", "0")]), "",
        ]
        report_txt = "\n".join(lines)
        out_file.write_text(report_txt, encoding="utf-8")
        print(report_txt)
        print(f"✅ Tripartite diagnostic report written to: {out_file.as_posix()}")
        bad_rows = [r for r in t1_rows if r[6] != "OK"]
        if enforce_ok and (bad_rows or t2_rows):
            mismatches = ", ".join(f"{r[0]}.{r[1]}={r[6]}" for r in bad_rows) or f"{len(t2_rows)} tuple deltas"
            raise ValueError(
                f"[TOOL-STATS-01] Tripartite Reconciliation Tollgate Failed: {mismatches}"
            )
        return out_file