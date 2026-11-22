# core/mixins/prep_targets_2d_multi_street/mixin_prep_targets_2d_multi_audit.py

from pathlib import Path
from typing import Any, Dict, Tuple
import duckdb


class PrepTargets2dMultiAuditMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_targets_2d_multi_street.parquet + 01_report_targets_2d_multi_street_tiers.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_2d_multi_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_2d_sn and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "prep_targets_2d_multi_street.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_2d_sn"
        )

    def generate_prep_targets_2d_multi_audit_report(
        self: Any,
        out_dir: Path,
        out_targets_2d_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_targets_2d_multi_street.parquet and writes 01_report_targets_2d_multi_street_tiers.txt."""
        return self._emit_2d_polygon_target_audit_report(
            out_dir=out_dir,
            out_targets_2d_table=out_targets_2d_table,
            audit_pq_name="audit_targets_2d_multi_street.parquet",
            report_txt_name="01_report_targets_2d_multi_street_tiers.txt",
            street_cond="n_adjacent_streets > 1",
            header_title="REPORT 01 — STAGE 34: 2D MULTI-STREET POLYGON TARGETS (sn_perim_tiers R1/R2@RES11, R3@RES10) & 3 STRATEGIES AUDIT",
            table1_title="--- TABLE 1: 2D MULTI-STREET TARGETS BY (ROLE, DIM 1, DIM 2, TUPLE_SLUG) & TIER BREAKDOWN ---",
        )
