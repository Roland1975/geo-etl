# core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow.parquet as pq

from core.mixins.base_processor import SchemaIntrospectionMixin

_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")
_STRATUM_TO_LEVEL_ID = {
    "STRATUM_0_DISCRETE_POLE": "LEVEL_0_DISCRETE",
    "STRATUM_1_PROXIMITY_R11": "LEVEL_1_RES11_NMS",
    "STRATUM_2_QUARTER_R10": "LEVEL_2_RES10_NMS",
    "STRATUM_3_CATCHMENT_R9": "LEVEL_3_RES9_NMS",
    "STRATUM_0_NON_ROUTED": "LEVEL_0_NON_ROUTED",
}


class TtMatrixTargetsPrepMixin(SchemaIntrospectionMixin):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-31], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-49]
    Loads wide_daas_kpis_cfg.csv into DuckDB and emits audit_tt_matrix_kpis.parquet +
    01_report_centrality_kpis_and_barrier_anomalies.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    presorted_chunks_dir: Optional[Path]

    def get_wide_daas_kpis_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads wide_daas_kpis_cfg.csv into tmp_cfg_wide_daas_kpis_38 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "compute_tt_matrix_res12.wide_daas_kpis_cfg_csv", "tmp_cfg_wide_daas_kpis_38"
        )

    def _stream_windowed_pivot_disk(
        self: Any,
        s2_base: str,
        pivot_stmt: str,
        drop_ranked_stmt: str,
        final_stmts: List[str],
        win_bounds: List[Tuple[int, int]],
    ) -> int:
        """1. Streams presorted Z-Order pivot chunks to disk in O(1) RAM [GLOBAL-ARC-43] [GLOBAL-ARC-50]."""
        _, chunks_dir = self.create_temp_workspace("tt_mat_r12_chunks")
        rg_size = int(self.config["global.parquet_row_group_size"])
        enclave_perim_max_m = float(self.config["compute_tt_matrix_res12.barrier_enclave_perim_max_m"])
        enclave_tt_min_s = int(self.config["compute_tt_matrix_res12.barrier_enclave_tt_min_s"])
        bf_row = self.conn.execute(
            "SELECT floor_or_cap_val::DOUBLE FROM tmp_cfg_wide_daas_kpis_38 "
            "WHERE TRIM(kpi_col_name) = 'barrier_ratio_park_walk'"
        ).fetchone()
        if bf_row is None or bf_row[0] is None or float(bf_row[0]) <= 0.0:
            raise ValueError("[REG-VAL-05] [GLOBAL-ARC-25] Invalid or missing barrier_ratio_park_walk floor_or_cap_val.")
        barrier_floor_m = float(bf_row[0])
        br_expr = (
            f"ROUND(GREATEST(1.0, COALESCE(p.d1_park_walk_m, m.dist_park_perim_m) / "
            f"GREATEST({barrier_floor_m}, m.dist_park_perim_m, COALESCE(p.eu_park_m, {barrier_floor_m}))), 2)::DOUBLE"
        )
        final_select_tmpl = final_stmts[0].split(" AS\n", 1)[1]
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_tt_pivot_top5_acc ("
            "h3_res12 BIGINT, nearest_park_label VARCHAR, d1_park_walk_m INTEGER)"
        )
        total_rows = 0
        try:
            for w_idx, (r12_lo, r12_hi) in enumerate(win_bounds):
                self.conn.execute(self.render_sql(s2_base, r12_lo=r12_lo, r12_hi=r12_hi))
                self.conn.execute(pivot_stmt)
                self.conn.execute(drop_ranked_stmt)
                win_select_sql = self.render_sql(final_select_tmpl, r12_lo=r12_lo, r12_hi=r12_hi)
                chunk_pq = chunks_dir / f"chunk_{w_idx:05d}.parquet"
                self.conn.execute(
                    f"COPY ({win_select_sql}) TO '{chunk_pq.as_posix()}' "
                    f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
                )
                w_rows = int(pq.read_metadata(chunk_pq).num_rows)
                if w_rows > 0:
                    total_rows += w_rows
                    self.conn.execute(
                        f"INSERT INTO tmp_tt_pivot_top5_acc "
                        f"SELECT m.h3_res12::BIGINT, p.nearest_park_label::VARCHAR, p.d1_park_walk_m::INTEGER "
                        f"FROM tmp_tt_road_magnets m "
                        f"SEMI JOIN tmp_tt_active_r12 a ON m.h3_res12 = a.h3_res12 AND a.h3_res12 BETWEEN {r12_lo} AND {r12_hi} "
                        f"LEFT JOIN tmp_tt_pivot_aux p ON m.h3_res12 = p.h3_res12 "
                        f"WHERE m.h3_res12 BETWEEN {r12_lo} AND {r12_hi} "
                        f"ORDER BY CASE WHEN COALESCE(m.dist_park_perim_m, 9999.0) <= {enclave_perim_max_m} "
                        f"AND COALESCE(p.pk_tt1::SMALLINT, 0) >= {enclave_tt_min_s} THEN 0 ELSE 1 END ASC, "
                        f"{br_expr} DESC, COALESCE(p.pk_tt1::SMALLINT, 0) DESC, m.h3_res12 ASC LIMIT 5"
                    )
                else:
                    chunk_pq.unlink(missing_ok=True)
                self.conn.execute("DROP TABLE IF EXISTS tmp_tt_pivot_aux; DROP TABLE IF EXISTS tmp_tt_gravity_circuity")
        finally:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_tt_entity_targets; DROP TABLE IF EXISTS tmp_tt_tgt_coords; "
                "DROP TABLE IF EXISTS tmp_tt_pivot_aux; DROP TABLE IF EXISTS tmp_tt_gravity_circuity; "
                "DROP TABLE IF EXISTS tmp_tt_macro_edges_scoped; DROP TABLE IF EXISTS tmp_tt_active_r12; "
                "DROP TABLE IF EXISTS tmp_tt_probes_dedup"
            )
            for stmt in final_stmts[1:]:
                self.conn.execute(stmt)
        if total_rows == 0:
            self.conn.execute("DROP TABLE IF EXISTS tmp_tt_pivot_top5_acc")
            return 0
        self.conn.execute("ALTER TABLE tmp_tt_pivot_top5_acc RENAME TO tmp_tt_pivot_aux")
        self.presorted_chunks_dir = chunks_dir
        return total_rows

    def _run_windowed_tt_matrix_pivot(
        self: Any,
        s2_base: str,
        s3_rendered: str,
        output_table_name: str,
    ) -> int:
        """1. Executes 02_tt_matrix_and_edges.sql + pivot over disjoint Z-Order H3 Res 12 windows [GLOBAL-ARC-50]."""
        self.presorted_chunks_dir = None
        s3_stmts = [st.strip() for st in s3_rendered.split(";") if st.strip()]
        pivot_stmt, drop_ranked_stmt, final_stmts = s3_stmts[0], s3_stmts[1], s3_stmts[2:]
        win_size = max(1, int(self.config["compute_tt_matrix_res12.z_order_window_size"]))
        win_bounds = [
            (int(r[0]), int(r[1]))
            for r in self.conn.execute(
                "WITH ordered AS ("
                "SELECT h3_res12::BIGINT AS h3_res12, "
                f"((row_number() OVER (ORDER BY h3_res12 ASC) - 1) // {win_size})::BIGINT AS win_id "
                "FROM (SELECT DISTINCT h3_res12::BIGINT AS h3_res12 FROM tmp_tt_road_magnets "
                "WHERE h3_res12 IS NOT NULL AND h3_res12 > 0)"
                ") SELECT MIN(h3_res12), MAX(h3_res12) FROM ordered GROUP BY win_id ORDER BY win_id ASC"
            ).fetchall()
        ]
        if not win_bounds:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_tt_entity_targets; DROP TABLE IF EXISTS tmp_tt_tgt_coords; "
                "DROP TABLE IF EXISTS tmp_tt_macro_edges_scoped; DROP TABLE IF EXISTS tmp_tt_active_r12; "
                "DROP TABLE IF EXISTS tmp_tt_probes_dedup"
            )
            return 0
        if str(self.config["engine.mode"]).strip().lower() == "disk":
            return self._stream_windowed_pivot_disk(s2_base, pivot_stmt, drop_ranked_stmt, final_stmts, win_bounds)
        try:
            try:
                for w_idx, (r12_lo, r12_hi) in enumerate(win_bounds):
                    self.conn.execute(self.render_sql(s2_base, r12_lo=r12_lo, r12_hi=r12_hi))
                    self.conn.execute(pivot_stmt)
                    self.conn.execute(drop_ranked_stmt)
                    if w_idx == 0:
                        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_tt_pivot_acc AS SELECT * FROM tmp_tt_pivot_aux")
                        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_tt_gc_acc AS SELECT * FROM tmp_tt_gravity_circuity")
                    else:
                        self.conn.execute("INSERT INTO tmp_tt_pivot_acc SELECT * FROM tmp_tt_pivot_aux")
                        self.conn.execute("INSERT INTO tmp_tt_gc_acc SELECT * FROM tmp_tt_gravity_circuity")
                    self.conn.execute("DROP TABLE IF EXISTS tmp_tt_pivot_aux; DROP TABLE IF EXISTS tmp_tt_gravity_circuity")
            finally:
                self.conn.execute(
                    "DROP TABLE IF EXISTS tmp_tt_entity_targets; DROP TABLE IF EXISTS tmp_tt_tgt_coords; "
                    "DROP TABLE IF EXISTS tmp_tt_macro_edges_scoped"
                )
            n_edges = self.conn.execute("SELECT COUNT(*) FROM tmp_tt_gc_acc").fetchone()
            if not n_edges or int(n_edges[0]) == 0:
                self.conn.execute("DROP TABLE IF EXISTS tmp_tt_pivot_acc; DROP TABLE IF EXISTS tmp_tt_gc_acc")
                return 0
            self.conn.execute(
                "ALTER TABLE tmp_tt_pivot_acc RENAME TO tmp_tt_pivot_aux; "
                "ALTER TABLE tmp_tt_gc_acc RENAME TO tmp_tt_gravity_circuity"
            )
            self.conn.execute(self.render_sql(final_stmts[0], r12_lo=0, r12_hi=9223372036854775807))
            for stmt in final_stmts[1:]:
                self.conn.execute(stmt)
        finally:
            self.conn.execute("DROP TABLE IF EXISTS tmp_tt_probes_dedup; DROP TABLE IF EXISTS tmp_tt_active_r12")
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {output_table_name}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def generate_tt_matrix_kpis_audit_report(
        self: Any,
        out_dir: Path,
        output_table_name: str,
    ) -> Tuple[Path, Path]:
        """
        1. Computes 10-column batched distribution metrics across all active numeric KPIs in wide_daas_kpis_cfg.csv.
        2. Materializes audit_tt_matrix_kpis.parquet and writes 01_report_centrality_kpis_and_barrier_anomalies.txt.
        """
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_tt_matrix_kpis.parquet"
        report_txt = reports_dir / "01_report_centrality_kpis_and_barrier_anomalies.txt"

        cfg_rows = self.get_wide_daas_kpis_cfg()
        active_kpis: List[Tuple[int, str, str, str, str, str, str]] = []
        for idx, (col_name, row_cfg) in enumerate(cfg_rows.items()):
            if str(row_cfg["enabled"]).strip().lower() != "true":
                continue
            rule_enum = str(row_cfg["calc_rule_enum"]).strip()
            if rule_enum == "SPINE_IDENTITY" and col_name != "dist_to_parent_anchor_m":
                continue
            stratum = str(row_cfg["routing_stratum"]).strip()
            lvl_id = _STRATUM_TO_LEVEL_ID[stratum]
            r_mode = str(row_cfg["routing_mode"]).strip()
            max_tt = float(row_cfg["max_tt_filter_s"])
            f_cap = float(row_cfg["floor_or_cap_val"])
            if rule_enum in ("KTH_NEAREST_TT_S", "DELTA_TT_K_MINUS_1_S") and max_tt > 0:
                uncap_cond = f"{col_name} IS NOT NULL AND CAST({col_name} AS DOUBLE) < {max_tt}"
            elif rule_enum in ("STAGE20_NUISANCE_DIST", "MEDIAN_CIRCUITY_RATIO") and f_cap > 0:
                uncap_cond = f"{col_name} IS NOT NULL AND CAST({col_name} AS DOUBLE) < {f_cap}"
            else:
                uncap_cond = f"{col_name} IS NOT NULL"
            active_kpis.append((idx, col_name, lvl_id, stratum, rule_enum, r_mode, uncap_cond))

        kpi_stats_rows: List[Tuple[Any, ...]] = []
        for b_start in range(0, len(active_kpis), 10):
            batch = active_kpis[b_start : b_start + 10]
            agg_parts: List[str] = []
            sel_parts: List[str] = []
            for j, (_, col_name, _, _, _, _, uncap_cond) in enumerate(batch):
                agg_parts.append(
                    f"ROUND(COUNT(*) FILTER (WHERE {col_name} IS NULL) * 100.0 / NULLIF(COUNT(*), 0), 2)::DOUBLE AS n_{j}, "
                    f"ROUND(COUNT(*) FILTER (WHERE {uncap_cond}) * 100.0 / NULLIF(COUNT(*), 0), 2)::DOUBLE AS u_{j}, "
                    f"ROUND(COALESCE(MIN(CAST({col_name} AS DOUBLE)), 0.0), 2)::DOUBLE AS mn_{j}, "
                    f"QUANTILE_CONT(CAST({col_name} AS DOUBLE), [0.10, 0.25, 0.50, 0.75, 0.90]) AS qs_{j}, "
                    f"ROUND(COALESCE(MAX(CAST({col_name} AS DOUBLE)), 0.0), 2)::DOUBLE AS mx_{j}, "
                    f"ROUND(COALESCE(AVG(CAST({col_name} AS DOUBLE)), 0.0), 2)::DOUBLE AS av_{j}"
                )
                sel_parts.append(
                    f"n_{j}, u_{j}, mn_{j}, "
                    f"ROUND(COALESCE(qs_{j}[1], 0.0), 2)::DOUBLE, ROUND(COALESCE(qs_{j}[2], 0.0), 2)::DOUBLE, "
                    f"ROUND(COALESCE(qs_{j}[3], 0.0), 2)::DOUBLE, ROUND(COALESCE(qs_{j}[4], 0.0), 2)::DOUBLE, "
                    f"ROUND(COALESCE(qs_{j}[5], 0.0), 2)::DOUBLE, mx_{j}, av_{j}"
                )
            m_row = self.conn.execute(
                f"WITH agg AS (SELECT {', '.join(agg_parts)} FROM {output_table_name}) SELECT {', '.join(sel_parts)} FROM agg"
            ).fetchone()
            if m_row is not None:
                for j, (idx, col_name, lvl_id, stratum, rule_enum, r_mode, _) in enumerate(batch):
                    kpi_stats_rows.append((idx, col_name, lvl_id, stratum, rule_enum, r_mode, *m_row[j * 10 : (j + 1) * 10]))

        s4 = (_TT_SQL_DIR / "04_block_batches.sql").read_text(encoding="utf-8")
        try:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_tt_kpi_stats_rows ("
                "ord_idx INTEGER, kpi_col_name VARCHAR, level_id VARCHAR, routing_stratum VARCHAR, "
                "calc_rule_enum VARCHAR, routing_mode VARCHAR, null_pct DOUBLE, uncapped_pct DOUBLE, "
                "min_val DOUBLE, p10_val DOUBLE, p25_val DOUBLE, median_val DOUBLE, "
                "p75_val DOUBLE, p90_val DOUBLE, max_val DOUBLE, mean_val DOUBLE)"
            )
            if kpi_stats_rows:
                self.conn.executemany(
                    "INSERT INTO tmp_tt_kpi_stats_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    kpi_stats_rows,
                )
            q_stats = (
                "SELECT kpi_col_name, level_id, routing_stratum, calc_rule_enum, routing_mode, "
                "null_pct, uncapped_pct, min_val, p10_val, p25_val, median_val, p75_val, p90_val, max_val, mean_val "
                "FROM tmp_tt_kpi_stats_rows ORDER BY ord_idx ASC"
            )
            stats_rows = self.export_audit_parquet(q_stats, audit_pq)
            self.conn.execute(
                self.render_sql(
                    s4,
                    output_table_name=output_table_name,
                    enclave_perim_max_m=float(self.config["compute_tt_matrix_res12.barrier_enclave_perim_max_m"]),
                    enclave_tt_min_s=int(self.config["compute_tt_matrix_res12.barrier_enclave_tt_min_s"]),
                )
            )
            viol_row = self.conn.execute("SELECT total_magnets, order_violation_cnt FROM tmp_tt_order_violations").fetchone() or (0, 0)
            tot_mag, viol_cnt = int(viol_row[0]), int(viol_row[1])
            top5_rows = self.conn.execute("SELECT * FROM tmp_tt_barrier_enclave_top5").fetchall()
        finally:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_tt_kpi_stats_rows; "
                "DROP TABLE IF EXISTS tmp_tt_pivot_aux; "
                "DROP TABLE IF EXISTS tmp_tt_road_magnets; "
                "DROP TABLE IF EXISTS tmp_tt_order_violations; "
                "DROP TABLE IF EXISTS tmp_tt_barrier_enclave_top5"
            )

        kpi_target_map: Dict[str, str] = {
            col_name: str(row_cfg["target_group_or_slug"]).strip()
            for col_name, row_cfg in cfg_rows.items()
        }
        report_txt.write_text(
            self.format_tt_kpis_ascii_report(
                stats_rows,
                viol_cnt,
                tot_mag,
                top5_rows,
                present_cat_keys=getattr(self, "_present_target_cat_keys", None),
                kpi_target_map=kpi_target_map,
            ),
            encoding="utf-8",
        )
        return audit_pq, report_txt
