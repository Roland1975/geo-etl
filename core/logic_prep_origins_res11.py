# core/logic_prep_origins_res11.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.prep_origins_res11 import PrepOriginsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_ORIGINS_SQL_DIR = Path("core/sql/prep_origins_res11")

__all__ = ["PrepOriginsRes11Processor"]


class PrepOriginsRes11Processor(PrepOriginsAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-DL-02], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    1NF H3 Res 12 -> Origin Res 11 Reduction & Pure Euclidean Offset Mapping Engine.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(
        self, out_origins_table: str, out_map_table: str
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_origins_table}")
        self.conn.execute(f"DROP TABLE IF EXISTS {out_map_table}")
        self.create_empty_contract_relation(
            out_origins_table, ParquetContractValidator.get_origins_res11_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_map_table, ParquetContractValidator.get_origin_res12_to_res11_map_contract(), is_view=False
        )

    def _build_origins_and_map(
        self,
        road_topo_expr: Optional[str],
        magnets_expr: Optional[str],
        out_origins_table: str,
        out_map_table: str,
    ) -> int:
        """1. Executes 01_origins_and_res12_map.sql and returns origin_res11 count."""
        self.load_cfg_csv_to_temp_table(
            "prep_origins_res11.road_magnets_cfg_csv", "tmp_cfg_road_magnets_30"
        )
        t_cols = self.get_relation_columns(road_topo_expr) if road_topo_expr else []
        m_cols = self.get_relation_columns(magnets_expr) if magnets_expr else []
        if (not t_cols or "geometry" not in t_cols) and (not m_cols or "geometry" not in m_cols):
            return 0

        if t_cols and "geometry" in t_cols:
            topo_src = str(road_topo_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_road_topo", ParquetContractValidator.get_road_topology_res12_contract(metric_crs=self.metric_crs), is_view=True
            )
            topo_src = "tmp_empty_road_topo"

        if m_cols and "geometry" in m_cols:
            mag_src = str(magnets_expr)
            mag_flow = "m.flow_direction" if "flow_direction" in m_cols else "NULL::VARCHAR"
            mag_int = "m.is_true_intersection" if "is_true_intersection" in m_cols else "NULL::BOOLEAN"
        else:
            self.create_empty_contract_relation(
                "tmp_empty_road_mags", ParquetContractValidator.get_road_magnets_res12_contract(metric_crs=self.metric_crs), is_view=True
            )
            mag_src = "tmp_empty_road_mags"
            mag_flow = "m.flow_direction"
            mag_int = "m.is_true_intersection"

        halo_km = float(self.config["global.halo_buffer_km"])
        if halo_km > 0.0 and "global.toi" in self.config:
            x0, y0, x1, y1 = [float(v) for v in self.config["global.toi"]]
            toi_filter_sql = f"lon >= {x0} AND lon <= {x1} AND lat >= {y0} AND lat <= {y1}"
        else:
            toi_filter_sql = "TRUE"

        s1 = (_ORIGINS_SQL_DIR / "01_origins_and_res12_map.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_topo_src_expr=topo_src,
                magnets_src_expr=mag_src,
                mag_flow_expr=mag_flow,
                mag_int_expr=mag_int,
                toi_filter_sql=toi_filter_sql,
                out_origins_table=out_origins_table,
                out_map_table=out_map_table,
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_origins_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_origins_res11(
        self,
        road_topo_expr: Optional[str],
        magnets_expr: Optional[str],
        out_origins_table: str,
        out_map_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes H3 Res 12 -> Origin Res 11 anchor reduction and offset map calculation."""
        t0 = time.time()
        with heartbeat_monitor("30.1 H3 Res 12 -> Origin Res 11 Anchor Reduction & Offset Map", "prep_origins_res11"):
            if self._build_origins_and_map(road_topo_expr, magnets_expr, out_origins_table, out_map_table) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in prep_origins_res11.")
                self._create_all_empty_outputs(out_origins_table, out_map_table)
                return []
        log_perf(
            "30.1 H3 Res 12 -> Origin Res 11 Anchor Reduction & Offset Map",
            t0,
            "prep_origins_res11",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["prep_origins_res11.export_ascii_reports"]):
            _, rep_txt = self.generate_prep_origins_audit_report(
                reports_out_dir, out_origins_table, out_map_table
            )
            return [rep_txt]
        return []
