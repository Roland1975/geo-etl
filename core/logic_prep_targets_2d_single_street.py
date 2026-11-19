# core/logic_prep_targets_2d_single_street.py
# VERSION ID: 05

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.prep_targets_2d_single_street import PrepTargets2dSingleAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_SINGLE_2D_SQL_DIR = Path("core/sql/prep_targets_2d_single_street")

__all__ = ["PrepTargets2dSingleStreetProcessor"]


class PrepTargets2dSingleStreetProcessor(PrepTargets2dSingleAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    1NF 2D Single-Street Polygon Routing Targets (s1_facade_tiers R1/R2@Res11, R3@Res10, zero h3_res12).
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_targets_2d_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_targets_2d_table}")
        self.create_empty_contract_relation(
            out_targets_2d_table, ParquetContractValidator.get_targets_2d_single_street_contract(), is_view=False
        )

    def _build_single_street_targets(
        self,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        road_topo_expr: Optional[str],
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_2d_table: str,
    ) -> int:
        """1. Executes 01_poly_perimeter_candidates.sql and 02_single_street_tiers.sql."""
        self.get_routing_tuples_2d_single_cfg()
        t_cols = self.get_relation_columns(road_topo_expr) if road_topo_expr else []
        o_cols = self.get_relation_columns(origins_res11_expr) if origins_res11_expr else []
        if not t_cols and not o_cols:
            return 0
        if self.prepare_2d_polygon_target_sources(
            ent_bld_expr, flt_tables, magnet_features_expr, "tmp_cfg_routing_tuples_2d_s1", include_terminals=False
        ) == 0:
            return 0

        topo_src = self.ensure_relation_or_empty(
            road_topo_expr if "geometry" in t_cols else None,
            "tmp_empty_2d_s1_topo",
            ParquetContractValidator.get_road_topology_res12_contract(),
        )
        orig_src = self.ensure_relation_or_empty(
            origins_res11_expr if "origin_res11" in o_cols else None,
            "tmp_empty_2d_s1_orig",
            ParquetContractValidator.get_origins_res11_contract(),
        )

        s1 = (_SINGLE_2D_SQL_DIR / "01_poly_perimeter_candidates.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_topo_expr=topo_src,
                origins_res11_expr=orig_src,
                facade_max_dist_m=float(self.config["prep_targets_2d_single_street.facade_max_dist_m"]),
                courtyard_fallback_max_dist_m=float(self.config["prep_targets_2d_single_street.courtyard_fallback_max_dist_m"]),
                bosa_door_max_dist_m=float(self.config["prep_targets_2d_single_street.bosa_door_max_dist_m"]),
                path_crossing_max_dist_m=float(self.config["prep_targets_2d_single_street.path_crossing_max_dist_m"]),
            )
        )
        s2 = (_SINGLE_2D_SQL_DIR / "02_single_street_tiers.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(s2, out_targets_2d_table=out_targets_2d_table))
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_targets_2d_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_targets_2d_single_street(
        self,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        road_topo_expr: Optional[str],
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_targets_2d_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes single-street 2D polygon target qualification (s1_facade_tiers R1/R2@Res11, R3@Res10)."""
        t0 = time.time()
        with heartbeat_monitor("33.1 2D Single-Street Polygon Targets (s1_facade_tiers)", "prep_targets_2d_single_street"):
            if self._build_single_street_targets(
                ent_bld_expr, flt_tables, road_topo_expr, magnet_features_expr, origins_res11_expr, out_targets_2d_table
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in prep_targets_2d_single_street.")
                self._create_all_empty_outputs(out_targets_2d_table)
                return []
        log_perf(
            "33.1 2D Single-Street Polygon Targets (s1_facade_tiers)",
            t0,
            "prep_targets_2d_single_street",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["prep_targets_2d_single_street.export_ascii_reports"]):
            _, rep_txt = self.generate_prep_targets_2d_single_audit_report(reports_out_dir, out_targets_2d_table)
            return [rep_txt]
        return []
