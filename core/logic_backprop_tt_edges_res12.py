# core/logic_backprop_tt_edges_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb
import pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.mixins.backprop_tt_edges_res12 import BackpropRes12AuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, load_valhalla_routing_profiles_csv, log_perf

logger = logging.getLogger(__name__)
_BACKPROP_SQL_DIR = Path("core/sql/backprop_tt_edges_res12")

__all__ = ["BackpropTtEdgesRes12Processor"]


class BackpropTtEdgesRes12Processor(BackpropRes12AuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    100% SQL Vectorized Backpropagation Engine (res11/res9 -> res12) with ONEWAY Detour & Transit Synthesis.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.presorted_chunks_dir: Optional[Path] = None

    def _create_all_empty_outputs(self, out_edges_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.presorted_chunks_dir = None
        self.conn.execute(f"DROP VIEW IF EXISTS {out_edges_table}; DROP TABLE IF EXISTS {out_edges_table}")
        self.create_empty_contract_relation(
            out_edges_table, ParquetContractValidator.get_tt_edges_res12_contract(), is_view=False
        )

    def _build_backprop_edges_res12(
        self,
        origins_res11_expr: Optional[str],
        origin_map_expr: Optional[str],
        targets_0d_expr: Optional[str],
        targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str],
        targets_2d_sn_expr: Optional[str],
        sparse_edges_expr: Optional[str],
        macro_edges_expr: Optional[str],
        out_edges_table: str,
    ) -> int:
        """1. Executes 01_prepare_backprop_targets.sql and 02_backprop_res12_edges.sql."""
        self.get_routing_tuples_37_cfg()
        self.load_cfg_csv_to_temp_table(
            "backprop_tt_edges_res12.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_37"
        )
        if not origins_res11_expr or not origin_map_expr:
            return 0
        if not self.get_relation_columns(origins_res11_expr) or not self.get_relation_columns(origin_map_expr):
            return 0

        v = ParquetContractValidator(metric_crs=self.metric_crs)
        t0d_s = self.ensure_relation_or_empty(
            targets_0d_expr, "tmp_empty_37_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract()
        )
        t1d_s = self.ensure_relation_or_empty(
            targets_1d_expr, "tmp_empty_37_t1d", v.get_contract("ov_targets_1d_line_res11")
        )
        t2d_s1 = self.ensure_relation_or_empty(
            targets_2d_s1_expr, "tmp_empty_37_t2d_s1", v.get_contract("ov_targets_2d_single_street")
        )
        t2d_sn = self.ensure_relation_or_empty(
            targets_2d_sn_expr, "tmp_empty_37_t2d_sn", v.get_contract("ov_targets_2d_multi_street")
        )
        sp_s = self.ensure_relation_or_empty(
            sparse_edges_expr, "tmp_empty_37_sparse", ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
        )
        mac_s = self.ensure_relation_or_empty(
            macro_edges_expr, "tmp_empty_37_macro", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract()
        )

        walk_mps = float(self.config["backprop_tt_edges_res12.offset_walk_speed_mps"])
        bike_mps = float(self.config["backprop_tt_edges_res12.offset_bike_speed_mps"])
        auto_mps = float(self.config["backprop_tt_edges_res12.offset_auto_speed_mps"])
        detour_f = float(self.config["backprop_tt_edges_res12.oneway_detour_factor"])
        wait_pen_s = int(self.config["backprop_tt_edges_res12.transit_wait_penalty_sec"])
        tram_mps = float(self.config["backprop_tt_edges_res12.transit_tram_rail_speed_mps"])
        bus_mps = float(self.config["backprop_tt_edges_res12.transit_bus_speed_mps"])
        cfg_max_edge = int(self.config["backprop_tt_edges_res12.max_edge_tt_sec"])
        routable_profs = [p for p in load_valhalla_routing_profiles_csv(self.config) if p["is_matrix_routable"]]
        max_edge_sec = max([cfg_max_edge] + [int(c) * 60 for p in routable_profs for c in p["contours"]])
        max_stored_tt = int(self.config["global.valhalla_max_stored_tt_sec"])
        enable_tc_sql = "TRUE" if bool(self.config["backprop_tt_edges_res12.enable_transit_synthesis"]) else "FALSE"

        s1 = (_BACKPROP_SQL_DIR / "01_prepare_backprop_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                origins_res11_expr=origins_res11_expr,
                targets_0d_expr=t0d_s,
                targets_1d_expr=t1d_s,
                targets_2d_s1_expr=t2d_s1,
                targets_2d_sn_expr=t2d_sn,
                sparse_edges_expr=sp_s,
                offset_walk_mps=walk_mps,
            )
        )
        n_tgts = self.conn.execute("SELECT COUNT(*) FROM tmp_bp_target_nodes").fetchone()
        if not n_tgts or int(n_tgts[0]) == 0:
            return 0

        self.presorted_chunks_dir = None
        sw_size = int(self.config["backprop_tt_edges_res12.h3_res6_wave_size"])
        if sw_size < 1:
            raise ValueError(f"[GLOBAL-ARC-25] [REG-VAL-05] h3_res6_wave_size must be >= 1, got {sw_size}.")
        win_size = int(self.config["backprop_tt_edges_res12.z_order_window_size"])
        if win_size < 1:
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-50] z_order_window_size must be >= 1, got {win_size}.")

        s2 = (_BACKPROP_SQL_DIR / "02_backprop_res12_edges.sql").read_text(encoding="utf-8")
        s2_base = self.render_sql(
            s2,
            origin_map_expr=origin_map_expr,
            sparse_edges_expr=sp_s,
            macro_edges_expr=mac_s,
            oneway_detour_factor=detour_f,
            offset_walk_mps=walk_mps,
            offset_bike_mps=bike_mps,
            offset_auto_mps=auto_mps,
            transit_wait_penalty_sec=wait_pen_s,
            transit_tram_rail_speed_mps=tram_mps,
            transit_bus_speed_mps=bus_mps,
            max_edge_tt_sec=max_edge_sec,
            max_stored_tt_sec=max_stored_tt,
            enable_transit_synthesis_sql=enable_tc_sql,
            out_edges_table=out_edges_table,
        )
        s2_stmts = [st.strip() for st in s2_base.split(";") if st.strip()]
        stmt_r11, stmt_edges, stmt_drops = s2_stmts[0], s2_stmts[1], s2_stmts[2:]
        r6_rows = self.conn.execute(
            f"WITH base_m AS ("
            f"SELECT h3_res12::BIGINT AS h3_res12, origin_res11::BIGINT AS origin_res11, "
            f"h3_to_parent_macro(origin_res11, 6)::BIGINT AS h3_res6 FROM {origin_map_expr} "
            f"WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 AND origin_res11 IS NOT NULL AND origin_res11 > 0"
            f") SELECT h3_res6, MIN(origin_res11)::BIGINT, MAX(origin_res11)::BIGINT, "
            f"MIN(h3_res12)::BIGINT, MAX(h3_res12)::BIGINT FROM base_m GROUP BY h3_res6 ORDER BY h3_res6 ASC"
        ).fetchall()
        if not r6_rows:
            for d_stmt in stmt_drops:
                self.conn.execute(d_stmt)
            self.conn.execute("DROP TABLE IF EXISTS tmp_bp_res11_edges")
            return 0

        super_waves = [r6_rows[i : i + sw_size] for i in range(0, len(r6_rows), sw_size)]
        select_tmpl = stmt_edges.split(" AS\n", 1)[1]
        rg_size = int(self.config["global.parquet_row_group_size"])
        _, chunks_dir = self.create_temp_workspace("bp_r12_chunks")
        r11_counts: Dict[str, int] = {}
        chunk_idx, total_rows = 0, 0
        try:
            for sw in super_waves:
                o11_lo, o11_hi = min(int(r[1]) for r in sw), max(int(r[2]) for r in sw)
                sw_r12_lo, sw_r12_hi = min(int(r[3]) for r in sw), max(int(r[4]) for r in sw)
                self.conn.execute(self.render_sql(stmt_r11, o11_lo=o11_lo, o11_hi=o11_hi))
                for m_k, m_c in self.conn.execute(
                    "SELECT mode::VARCHAR, COUNT(*)::BIGINT FROM tmp_bp_res11_edges GROUP BY 1"
                ).fetchall():
                    ms = str(m_k)
                    r11_counts[ms] = (r11_counts[ms] if ms in r11_counts else 0) + int(m_c)
                win_bounds = [
                    (int(r[0]), int(r[1]))
                    for r in self.conn.execute(
                        "WITH ordered AS ("
                        "SELECT h3_res12::BIGINT AS h3_res12, "
                        f"((row_number() OVER (ORDER BY h3_res12 ASC) - 1) // {win_size})::BIGINT AS win_id "
                        f"FROM (SELECT DISTINCT h3_res12::BIGINT AS h3_res12 FROM {origin_map_expr} "
                        f"WHERE h3_res12 IS NOT NULL AND h3_res12 > 0 AND h3_res12 BETWEEN {sw_r12_lo} AND {sw_r12_hi})"
                        ") SELECT MIN(h3_res12), MAX(h3_res12) FROM ordered GROUP BY win_id ORDER BY win_id ASC"
                    ).fetchall()
                ]
                for r12_lo, r12_hi in win_bounds:
                    win_sql = self.render_sql(select_tmpl, r12_lo=r12_lo, r12_hi=r12_hi)
                    chunk_pq = chunks_dir / f"chunk_{chunk_idx:05d}.parquet"
                    self.conn.execute(
                        f"COPY ({win_sql}) TO '{chunk_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
                    )
                    w_rows = int(pq.read_metadata(chunk_pq).num_rows)
                    if w_rows > 0:
                        total_rows += w_rows
                        chunk_idx += 1
                    else:
                        chunk_pq.unlink(missing_ok=True)
                self.conn.execute("DROP TABLE IF EXISTS tmp_bp_res11_edges")
        finally:
            for d_stmt in stmt_drops:
                self.conn.execute(d_stmt)
            self.conn.execute("DROP TABLE IF EXISTS tmp_bp_res11_edges")

        if total_rows == 0:
            return 0
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_bp_r11_mode_counts (mode VARCHAR, edges_res11 BIGINT)")
        if r11_counts:
            self.conn.executemany("INSERT INTO tmp_bp_r11_mode_counts VALUES (?, ?)", sorted(r11_counts.items()))
        self.presorted_chunks_dir = chunks_dir
        self.conn.execute(f"DROP VIEW IF EXISTS {out_edges_table}; DROP TABLE IF EXISTS {out_edges_table}")
        self.create_chunks_view(out_edges_table, chunks_dir)
        return total_rows

    def process_backprop_edges_res12(
        self,
        origins_res11_expr: Optional[str],
        origin_map_expr: Optional[str],
        targets_0d_expr: Optional[str],
        targets_1d_expr: Optional[str],
        targets_2d_s1_expr: Optional[str],
        targets_2d_sn_expr: Optional[str],
        sparse_edges_expr: Optional[str],
        macro_edges_expr: Optional[str],
        out_edges_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes vectorized Res 11/9 -> Res 12 travel-time backpropagation and ASCII audit."""
        t0 = time.time()
        with heartbeat_monitor("37.1 Vectorized Backpropagation (Res 11/9 -> Res 12) & Transit Synthesis", "backprop_tt_edges_res12"):
            if self._build_backprop_edges_res12(
                origins_res11_expr,
                origin_map_expr,
                targets_0d_expr,
                targets_1d_expr,
                targets_2d_s1_expr,
                targets_2d_sn_expr,
                sparse_edges_expr,
                macro_edges_expr,
                out_edges_table,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in backprop_tt_edges_res12.")
                self._create_all_empty_outputs(out_edges_table)
                return []
        log_perf(
            "37.1 Vectorized Backpropagation (Res 11/9 -> Res 12) & Transit Synthesis",
            t0,
            "backprop_tt_edges_res12",
            conn=self.conn,
        )

        reports: List[Path] = []
        try:
            if reports_out_dir is not None and bool(self.config["backprop_tt_edges_res12.export_ascii_reports"]):
                _, rep_txt = self.generate_backprop_res12_audit_report(
                    reports_out_dir, out_edges_table, origin_map_expr=origin_map_expr
                )
                reports.append(rep_txt)
        finally:
            self.conn.execute("DROP TABLE IF EXISTS tmp_bp_res11_edges; DROP TABLE IF EXISTS tmp_bp_r11_mode_counts")
        return reports
