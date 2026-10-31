# tools/mixins/audit_tripartite/mixin_tripartite_scanner.py
# VERSION ID: 02

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_stats import (
    ENTITY_STAGE_IDS,
    get_theme_dimensions,
    pad_dim_expressions,
    resolve_theme_dim_sql,
)


class TripartiteScannerMixin:
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Scans MART, CUBE, and LIVE Parquets for tripartite diffs and rail anomalies."""

    @staticmethod
    def audit_stage_schema_tripartite(
        conn: duckdb.DuckDBPyConnection, run_dir: Path, config: Dict[str, Any], active_res: int
    ) -> List[Tuple[str, ...]]:
        register_core_spatial_udfs(conn)
        div_dir = get_stage_run_dir(config, run_dir, "build_division_store")
        div_pq = div_dir / "division_h3_res9_bridge.parquet"
        div_lvl = int(config["global.cube_division_level"])
        conn.execute("CREATE OR REPLACE TEMP TABLE tmp_div_commune (h3_cell BIGINT, division VARCHAR)")
        if div_pq.exists():
            conn.execute(
                f"INSERT INTO tmp_div_commune SELECT h3_cell::BIGINT, FIRST(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), ''), '<NULL>') ORDER BY division_id) "
                f"FROM read_parquet('{div_pq.as_posix()}') WHERE hierarchy_level = {div_lvl} AND h3_cell > 0 GROUP BY h3_cell"
            )
        cube_pq = get_stage_run_dir(config, run_dir, "map_res8_cube") / f"datamart_res8_cube_res{active_res}.parquet"
        mart_pq = get_stage_run_dir(config, run_dir, "reduce_res8_reports") / f"datamart_reduced_reports_res{active_res}.parquet"
        if not cube_pq.exists() or not mart_pq.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-27] Missing cube or mart Parquet in {run_dir.as_posix()}")
        conn.execute(f"CREATE OR REPLACE TEMP VIEW v_audit_cube AS SELECT * FROM read_parquet('{cube_pq.as_posix()}')")
        conn.execute(f"CREATE OR REPLACE TEMP VIEW v_audit_mart AS SELECT * FROM read_parquet('{mart_pq.as_posix()}')")

        rows_out: List[Tuple[str, ...]] = []
        for stage_id in ENTITY_STAGE_IDS:
            s_dir = get_stage_run_dir(config, run_dir, stage_id)
            for schema_key, dims in get_theme_dimensions(config).items():
                pq_file = s_dir / f"{schema_key}.parquet"
                if not pq_file.exists():
                    continue
                m_row = conn.execute(
                    f"SELECT COALESCE(SUM(n_obs),0), COALESCE(SUM(n_active),0), COUNT(*) FILTER (WHERE NOT is_cartesian_zero), COUNT(*) "
                    f"FROM v_audit_mart WHERE report_id = '{schema_key}' AND stage_id = '{stage_id}' AND h3_res = {active_res}"
                ).fetchone()
                c_row = conn.execute(
                    f"SELECT COALESCE(SUM(n_obs),0), COALESCE(SUM(n_active),0), COUNT(DISTINCT (dim_1, dim_2, dim_3, dim_4, dim_5)) "
                    f"FROM v_audit_cube WHERE report_id = '{schema_key}' AND stage_id = '{stage_id}' AND h3_res = {active_res}"
                ).fetchone()
                pq_expr = f"read_parquet('{pq_file.as_posix()}')"
                cols = [str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {pq_expr}").fetchall()]
                res_t = conn.execute(f"DESCRIBE SELECT misc FROM {pq_expr}").fetchone() if "misc" in cols else None
                s_keys = set(get_top_level_struct_keys(str(res_t[1]))) if res_t else set()
                d_sql = ", ".join(pad_dim_expressions([resolve_theme_dim_sql(d, s_keys, div_alias="div", root_cols=cols) for d in dims], 5))
                u_cnt = "1 + len(COALESCE(siblings_ids, []::VARCHAR[]))" if "siblings_ids" in cols else "1"
                c9_1to1 = (
                    "COALESCE(NULLIF(h3_cell, 0), h3_res9[1], 0)::BIGINT" if ("h3_cell" in cols and "h3_res9" in cols)
                    else ("COALESCE(h3_cell, 0)::BIGINT" if "h3_cell" in cols else ("COALESCE(h3_res9[1], 0)::BIGINT" if "h3_res9" in cols else f"h3_latlng_to_cell_udf(ST_Y(ST_Centroid(geometry)), ST_X(ST_Centroid(geometry)), {active_res})::BIGINT"))
                )
                l1_row = conn.execute(
                    f"WITH live_g AS (SELECT {d_sql}, COUNT(*)::BIGINT AS o, SUM({u_cnt})::BIGINT AS a FROM (SELECT *, {c9_1to1} AS cell_r9 FROM {pq_expr}) src "
                    f"LEFT JOIN tmp_div_commune div ON src.cell_r9 = div.h3_cell GROUP BY 1, 2, 3, 4, 5) SELECT COALESCE(SUM(o),0), COALESCE(SUM(a),0), COUNT(*) FROM live_g"
                ).fetchone()
                c9_qa = f"unnest(CASE WHEN len(COALESCE(h3_res9, []::BIGINT[])) > 0 THEN h3_res9 ELSE [0::BIGINT] END)" if ("h3_cell" not in cols and "h3_res9" in cols) else c9_1to1
                lqa_row = conn.execute(
                    f"WITH qa_g AS (SELECT {d_sql}, COUNT(*)::BIGINT AS o, SUM({u_cnt})::BIGINT AS a FROM (SELECT *, {c9_qa} AS cell_r9 FROM {pq_expr}) src "
                    f"LEFT JOIN tmp_div_commune div ON src.cell_r9 = div.h3_cell GROUP BY 1, 2, 3, 4, 5) SELECT COALESCE(SUM(o),0), COALESCE(SUM(a),0), COUNT(*) FROM qa_g"
                ).fetchone()
                m_tup = (int(m_row[0]), int(m_row[1]), int(m_row[2])) if m_row else (0, 0, 0)
                c_tup = (int(c_row[0]), int(c_row[1]), int(c_row[2])) if c_row else (0, 0, 0)
                l1_tup = (int(l1_row[0]), int(l1_row[1]), int(l1_row[2])) if l1_row else (0, 0, 0)
                qa_tup = (int(lqa_row[0]), int(lqa_row[1]), int(lqa_row[2])) if lqa_row else (0, 0, 0)
                status = "OK" if (m_tup == c_tup == l1_tup == qa_tup) else ("DIFF_UNNEST" if m_tup == c_tup == l1_tup else "DIFF_DIMS")
                rows_out.append((stage_id, schema_key, str(m_tup), str(c_tup), str(l1_tup), str(qa_tup), status))
        return rows_out

    @staticmethod
    def audit_transit_rail_anomalies(conn: duckdb.DuckDBPyConnection, run_dir: Path, config: Dict[str, Any]) -> List[Tuple[str, ...]]:
        diag_rows: List[Tuple[str, ...]] = []
        for stage_id in ENTITY_STAGE_IDS:
            for sk in ("transit_route", "transit_stop"):
                pq = get_stage_run_dir(config, run_dir, stage_id) / f"{sk}.parquet"
                if not pq.exists():
                    continue
                pq_e = f"read_parquet('{pq.as_posix()}')"
                cols = [str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM {pq_e}").fetchall()]
                eid = "COALESCE(NULLIF(entity_id, id), id)" if "entity_id" in cols else "id"
                h3_e = "SUM(CASE WHEN h3_res9 IS NULL OR len(h3_res9) = 0 THEN 1 ELSE 0 END)" if "h3_res9" in cols else "0"
                q = f"SELECT COALESCE(CAST(misc.operator AS VARCHAR), '<NULL>'), COALESCE(CAST(misc.route_type AS VARCHAR), '<NULL>'), COUNT(*), COUNT(DISTINCT id), COUNT(DISTINCT regexp_replace({eid}::VARCHAR, '_[0-9a-f]+_[0-9]+$', '')), COUNT(DISTINCT regexp_replace({eid}::VARCHAR, '_[0-9a-f]{{15}}_[0-9]+$', '')), {h3_e} FROM {pq_e} GROUP BY 1, 2 ORDER BY 1, 2"
                diag_rows.extend((stage_id, sk, str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", str(int(r[6] or 0))) for r in conn.execute(q).fetchall())
        s18_pq = get_stage_run_dir(config, run_dir, "build_super_entity_store") / "super_entities_atomic.parquet"
        if s18_pq.exists():
            q18 = f"SELECT entity_role, primary_cat, secondary_cat, COUNT(*), COUNT(DISTINCT entity_id), SUM(CASE WHEN h3_res9 IS NULL OR len(h3_res9) = 0 THEN 1 ELSE 0 END) FROM read_parquet('{s18_pq.as_posix()}') WHERE entity_role IN ('TRANSIT_ROUTE', 'TRANSIT_STOP') GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
            diag_rows.extend(("build_super_entity_store", str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[4]):,}", f"{int(r[4]):,}", str(int(r[5] or 0))) for r in conn.execute(q18).fetchall())
        return diag_rows