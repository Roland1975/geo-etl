# core/logic_prep_targets_1d_line.py
# VERSION ID: 02

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.prep_targets_1d_line import PrepTargets1dAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_TARGETS_1D_SQL_DIR = Path("core/sql/prep_targets_1d_line")

__all__ = ["PrepTargets1dLineProcessor"]


class PrepTargets1dLineProcessor(PrepTargets1dAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    1NF 1D Network Entry Routing Targets (Motorway Onramp Junctions vs Primary/Secondary True Intersections) at H3 Res 11.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._routing_tuples_1d_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None

    def _create_all_empty_outputs(self, out_targets_1d_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_targets_1d_table}")
        self.create_empty_contract_relation(
            out_targets_1d_table, ParquetContractValidator.get_targets_1d_line_res11_contract(), is_view=False
        )

    def _build_targets_1d_line(
        self,
        road_topo_expr: Optional[str],
        hw_targets_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_1d_table: str,
    ) -> int:
        """1. Executes 01_targets_1d_onramps_and_intersections.sql and returns qualified 1D target count."""
        self.get_routing_tuples_1d_cfg()
        t_cols = self.get_relation_columns(road_topo_expr) if road_topo_expr else []
        h_cols = self.get_relation_columns(hw_targets_expr) if hw_targets_expr else []
        if not t_cols and not h_cols:
            return 0

        has_topo = bool(t_cols and "geometry" in t_cols)
        if has_topo:
            topo_src = str(road_topo_expr)
            res_t = self.conn.execute(f"SELECT COUNT(*) FROM {topo_src}").fetchone()
            has_topo = bool(res_t and int(res_t[0]) > 0)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_1d_topo", ParquetContractValidator.get_road_topology_res12_contract(), is_view=True
            )
            topo_src = "tmp_empty_1d_topo"

        if h_cols and "target_res12" in h_cols:
            hw_src = str(hw_targets_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_1d_hw", ParquetContractValidator.get_highway_access_targets_contract(), is_view=True
            )
            hw_src = "tmp_empty_1d_hw"

        if origins_res11_expr and self.get_relation_columns(origins_res11_expr):
            orig_src = origins_res11_expr
        else:
            self.create_empty_contract_relation(
                "tmp_empty_1d_origins", ParquetContractValidator.get_origins_res11_contract(), is_view=True
            )
            orig_src = "tmp_empty_1d_origins"

        max_dist_m = (
            float(self.config["prep_targets_1d_line.onramp_junction_max_dist_m"])
            if "prep_targets_1d_line.onramp_junction_max_dist_m" in self.config
            else 150.0
        )
        s1 = (_TARGETS_1D_SQL_DIR / "01_targets_1d_onramps_and_intersections.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_topo_expr=topo_src,
                hw_targets_expr=hw_src,
                origins_res11_expr=orig_src,
                has_topo_sql="TRUE" if has_topo else "FALSE",
                onramp_junction_max_dist_m=max_dist_m,
                out_targets_1d_table=out_targets_1d_table,
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_targets_1d_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_targets_1d_line(
        self,
        road_topo_expr: Optional[str],
        hw_targets_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_1d_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes 1D network entry target qualification (onramp junctions vs true intersections)."""
        t0 = time.time()
        with heartbeat_monitor("32.1 1D Network Entry Targets (Onramps vs True Intersections)", "prep_targets_1d_line"):
            if self._build_targets_1d_line(
                road_topo_expr, hw_targets_expr, origins_res11_expr, out_targets_1d_table
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in prep_targets_1d_line.")
                self._create_all_empty_outputs(out_targets_1d_table)
                return []
        log_perf(
            "32.1 1D Network Entry Targets (Onramps vs True Intersections)",
            t0,
            "prep_targets_1d_line",
            conn=self.conn,
        )

        export_key = (
            "prep_targets_1d_line.export_ascii_reports"
            if "prep_targets_1d_line.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_prep_targets_1d_audit_report(reports_out_dir, out_targets_1d_table)
            return [rep_txt]
        return []
