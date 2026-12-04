# core/logic_prep_targets_0d_point.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.prep_targets_0d_point import PrepTargets0dAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_TARGETS_0D_SQL_DIR = Path("core/sql/prep_targets_0d_point")

__all__ = ["PrepTargets0dPointProcessor"]


class PrepTargets0dPointProcessor(PrepTargets0dAuditMixin, BaseProcessor):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    1NF 0D Point Routing Targets (POI, TRANSIT_STOP & NMS_POLE) at H3 Res 11 with Sovereign Hygiene Filter.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(self, out_targets_0d_table: str) -> None:
        """1. Generates a 0-row SSOT-typed table when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_targets_0d_table}")
        self.create_empty_contract_relation(
            out_targets_0d_table, ParquetContractValidator.get_targets_0d_point_res11_contract(), is_view=False
        )

    def _build_targets_0d_point(
        self,
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        origin_map_expr: Optional[str],
        out_targets_0d_table: str,
        elected_poles_expr: Optional[str] = None,
    ) -> int:
        """1. Executes 01_targets_0d_and_hygiene.sql and returns qualified 0D + NMS_POLE target count."""
        self.get_routing_tuples_0d_cfg()
        self.load_cfg_csv_to_temp_table(
            "prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_cfg_targets_0d_hygiene"
        )
        f_cols = self.get_relation_columns(magnet_features_expr) if magnet_features_expr else []
        p_cols = self.get_relation_columns(elected_poles_expr) if elected_poles_expr else []
        has_feat = bool(f_cols and "entity_id" in f_cols)
        has_poles = bool(p_cols and "pole_id" in p_cols)
        if not has_feat and not has_poles:
            return 0

        feat_src = self.ensure_relation_or_empty(
            magnet_features_expr if has_feat else None,
            "tmp_empty_31_mag_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
        )
        poles_src = self.ensure_relation_or_empty(
            elected_poles_expr if has_poles else None,
            "tmp_empty_31_nms_poles",
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
        )
        orig_src = self.ensure_relation_or_empty(
            origins_res11_expr,
            "tmp_empty_origins_r11",
            ParquetContractValidator.get_origins_res11_contract(),
        )
        map_src = self.ensure_relation_or_empty(
            origin_map_expr,
            "tmp_empty_origin_map",
            ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
        )

        hygiene_on = bool(self.config["prep_targets_0d_point.enable_sovereign_hygiene_filter"])
        s1 = (_TARGETS_0D_SQL_DIR / "01_targets_0d_and_hygiene.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnet_features_expr=feat_src,
                origins_res11_expr=orig_src,
                origin_map_expr=map_src,
                elected_poles_expr=poles_src,
                enable_hygiene_sql="TRUE" if hygiene_on else "FALSE",
                out_targets_0d_table=out_targets_0d_table,
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_targets_0d_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_targets_0d_point(
        self,
        magnet_features_expr: Optional[str],
        origins_res11_expr: Optional[str],
        origin_map_expr: Optional[str],
        out_targets_0d_table: str,
        reports_out_dir: Optional[Path] = None,
        elected_poles_expr: Optional[str] = None,
    ) -> List[Path]:
        """1. Executes 0D point target qualification, sovereign hygiene filtering, NMS pole injection, and origin_res11 colocation."""
        t0 = time.time()
        with heartbeat_monitor("31.1 0D Point Targets (POI, TRANSIT_STOP & NMS_POLE) & Sovereign Hygiene", "prep_targets_0d_point"):
            if self._build_targets_0d_point(
                magnet_features_expr, origins_res11_expr, origin_map_expr, out_targets_0d_table, elected_poles_expr
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in prep_targets_0d_point.")
                self._create_all_empty_outputs(out_targets_0d_table)
                return []
        log_perf(
            "31.1 0D Point Targets (POI, TRANSIT_STOP & NMS_POLE) & Sovereign Hygiene",
            t0,
            "prep_targets_0d_point",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["prep_targets_0d_point.export_ascii_reports"]):
            _, rep_txt = self.generate_prep_targets_0d_audit_report(reports_out_dir, out_targets_0d_table)
            return [rep_txt]
        return []
