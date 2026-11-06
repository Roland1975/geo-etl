# executors/exec_build_wide_feature_table_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseRoutingExecutor

logger = logging.getLogger(__name__)


class BuildWideFeatureTableRes12Executor(BaseRoutingExecutor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 52: Dual Wide Boolean & Count Feature Tables at H3 Resolution 12 Executor.
    """

    def _discover_wide12_inputs(self) -> Tuple[Optional[str], Optional[str], Dict[Tuple[str, int], str]]:
        """1. Discovers super_magnet_index, super_magnet_features, and polyfill_isochrones Parquets."""
        idx_file = self.find_upstream_file("super_magnet_index.parquet")
        feat_file = self.find_upstream_file("super_magnet_features.parquet")
        idx_expr = f"read_parquet('{idx_file.as_posix()}')" if idx_file else None
        feat_expr = f"read_parquet('{feat_file.as_posix()}')" if feat_file else None

        polyfill_exprs: Dict[Tuple[str, int], str] = {}
        poly_dir = self.inputs_dict["polyfill_isochrones"] if "polyfill_isochrones" in self.inputs_dict else None
        for _, mode, contour, _ in self.iter_routing_profiles(sep="_"):
            iso_name = self.iso_filename(mode, contour)
            cand = (poly_dir / iso_name) if (poly_dir and (poly_dir / iso_name).exists()) else self.find_upstream_file(iso_name)
            if cand is not None and cand.exists():
                polyfill_exprs[(mode, contour)] = f"read_parquet('{cand.as_posix()}')"
        return idx_expr, feat_expr, polyfill_exprs

    def execute(self) -> None:
        """1. Executes WideFeatureTableRes12Processor and exports/validates both Wide Res 12 Parquets."""
        logger.info(f"Starting Executor: Dual Wide Boolean & Count Feature Tables Res 12 under stage '{self.dag_id}'.")
        try:
            _ = float(self.config[f"{self.dag_id}.min_footprint_pct"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}") from e

        idx_expr, feat_expr, polyfill_exprs = self._discover_wide12_inputs()
        c_bool = ParquetContractValidator.get_wide_feature_bool_res12_contract()
        c_cnt = ParquetContractValidator.get_wide_feature_count_res12_contract()
        t_bool, t_cnt = "out_wide_feature_bool_res12", "out_wide_feature_count_res12"
        pq_bool = self.out_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = self.out_dir / "wide_feature_count_res12.parquet"

        with self.managed_processor(WideFeatureTableRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            n_tuples = proc.process_wide_tables_res12(
                idx_expr, feat_expr, polyfill_exprs, t_bool, t_cnt
            )
            cnt_b = self.export_and_validate(
                conn, t_bool, pq_bool, c_bool, rule_tag="[REG-WIDE-01]",
                require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            cnt_c = self.export_and_validate(
                conn, t_cnt, pq_cnt, c_cnt, rule_tag="[REG-WIDE-01]",
                require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully built Dual Wide Res 12 Tables ({n_tuples} tuples) -> "
                f"Bool: \033[1;92m{cnt_b}\033[0m | Count: \033[1;92m{cnt_c}\033[0m magnets saved. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="wide_feature_*_res12.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildWideFeatureTableRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
