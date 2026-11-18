# core/logic_build_pyramid_poles_nms.py
# VERSION ID: 01

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_pyramid_poles_nms import PyramidNmsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_polyfill_flat import expand_h3_grid_rings_to_flat_arrow_table
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_PYRAMID_NMS_SQL_DIR = Path("core/sql/build_pyramid_poles_nms")

__all__ = ["BuildPyramidPolesNmsProcessor"]


class BuildPyramidPolesNmsProcessor(PyramidNmsAuditMixin, BaseProcessor):
    """
    [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Multi-Scale Ring-3 Pyramid Aggregation (raw, aff, loco) & Adaptive BE NMS (k=3) Pole Election.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._pyramid_strata_nms_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None

    def _create_all_empty_outputs(
        self, out_pyramid_scores_table: str, out_elected_poles_table: str
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_pyramid_scores_table}")
        self.conn.execute(f"DROP TABLE IF EXISTS {out_elected_poles_table}")
        self.create_empty_contract_relation(
            out_pyramid_scores_table,
            ParquetContractValidator.get_magnet_pyramid_scores_res12_contract(),
            is_view=False,
        )
        self.create_empty_contract_relation(
            out_elected_poles_table,
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            is_view=False,
        )

    def _build_pyramid_poles_nms(
        self,
        magnet_features_expr: Optional[str],
        magnet_index_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_pyramid_scores_table: str,
        out_elected_poles_table: str,
    ) -> int:
        """1. Executes 01_local_masses_and_ring3_scores.sql, Zero-UNNEST PyArrow ring-3 expansion, and 02_nms_election_and_origin_attach.sql."""
        self.get_pyramid_strata_nms_cfg()
        f_cols = self.get_relation_columns(magnet_features_expr) if magnet_features_expr else []
        i_cols = self.get_relation_columns(magnet_index_expr) if magnet_index_expr else []
        if not f_cols and not i_cols:
            return 0

        if f_cols and "entity_id" in f_cols:
            feat_src = str(magnet_features_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_25_feat", ParquetContractValidator.get_super_magnet_features_contract(), is_view=True
            )
            feat_src = "tmp_empty_25_feat"

        if i_cols and "h3_res12" in i_cols:
            idx_src = str(magnet_index_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_25_idx", ParquetContractValidator.get_super_magnet_index_contract(), is_view=True
            )
            idx_src = "tmp_empty_25_idx"

        if origins_res11_expr and self.get_relation_columns(origins_res11_expr):
            orig_src = str(origins_res11_expr)
        else:
            self.create_empty_contract_relation(
                "tmp_empty_25_orig", ParquetContractValidator.get_origins_res11_contract(), is_view=True
            )
            orig_src = "tmp_empty_25_orig"

        n_row = self.conn.execute(
            "SELECT COALESCE(TRY_CAST(affluence_score AS DOUBLE), 50.0) "
            "FROM tmp_cfg_brands_affluence_25 WHERE TRIM(brand_pattern) = '<DEFAULT_NEUTRAL>' LIMIT 1"
        ).fetchone()
        score_neutral = float(n_row[0]) if n_row else 50.0

        s1 = (_PYRAMID_NMS_SQL_DIR / "01_local_masses_and_ring3_scores.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnet_features_expr=feat_src,
                magnet_index_expr=idx_src,
                score_neutral=score_neutral,
            )
        )
        mag_cnt_row = self.conn.execute("SELECT COUNT(*) FROM tmp_pyramid_active_magnets").fetchone()
        if not mag_cnt_row or int(mag_cnt_row[0]) == 0:
            return 0

        mass_cells = [
            int(r[0])
            for r in self.conn.execute(
                "SELECT DISTINCT cell_h3 FROM tmp_pyramid_cell_masses WHERE cell_h3 > 0 ORDER BY 1"
            ).fetchall()
        ]
        seed_arrow = expand_h3_grid_rings_to_flat_arrow_table(mass_cells, 3, include_center=True)
        cand_cells = sorted(set(seed_arrow.column("neighbor_cell").to_pylist()))
        r3_arrow = expand_h3_grid_rings_to_flat_arrow_table(cand_cells, 3, include_center=True)
        self.conn.register("tmp_ring3_expansion_arrow", r3_arrow)
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT * FROM tmp_ring3_expansion_arrow")
        self.conn.unregister("tmp_ring3_expansion_arrow")
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist >= 1")

        s2 = (_PYRAMID_NMS_SQL_DIR / "02_nms_election_and_origin_attach.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                origins_res11_expr=orig_src,
                out_pyramid_scores_table=out_pyramid_scores_table,
                out_elected_poles_table=out_elected_poles_table,
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_pyramid_scores_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_pyramid_poles_nms(
        self,
        magnet_features_expr: Optional[str],
        magnet_index_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_pyramid_scores_table: str,
        out_elected_poles_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes Multi-Scale Ring-3 Pyramid scoring, NMS (k=3) pole election, and origin_res11 attachment."""
        t0 = time.time()
        with heartbeat_monitor("25.1 Multi-Scale Ring-3 Pyramid Scores & Adaptive NMS (k=3) Poles", "build_pyramid_poles_nms"):
            if self._build_pyramid_poles_nms(
                magnet_features_expr,
                magnet_index_expr,
                origins_res11_expr,
                out_pyramid_scores_table,
                out_elected_poles_table,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_pyramid_poles_nms.")
                self._create_all_empty_outputs(out_pyramid_scores_table, out_elected_poles_table)
                return []
        log_perf(
            "25.1 Multi-Scale Ring-3 Pyramid Scores & Adaptive NMS (k=3) Poles",
            t0,
            "build_pyramid_poles_nms",
            conn=self.conn,
        )

        export_key = (
            "build_pyramid_poles_nms.export_ascii_reports"
            if "build_pyramid_poles_nms.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_pyramid_nms_audit_report(
                reports_out_dir, out_pyramid_scores_table, out_elected_poles_table
            )
            return [rep_txt]
        return []
