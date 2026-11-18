# executors/exec_build_wide_feature_table_res12.py
# VERSION ID: 05

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildWideFeatureTableRes12Executor(BaseExecutor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 52: Dual Wide Boolean & Count Feature Tables at H3 Resolution 12 Executor.
    """

    def _discover_wide12_inputs(
        self,
    ) -> Tuple[
        Optional[str], Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Optional[str]
    ]:
        """1. Discovers super_magnet_index, super_magnet_features, origins/poles/targets (25, 30..34), and res12_tt_edges."""
        def _pq(fname: str) -> Optional[str]:
            p = self.find_upstream_file(fname)
            return f"read_parquet('{p.as_posix()}')" if p else None

        return (
            _pq("super_magnet_index.parquet"),
            _pq("super_magnet_features.parquet"),
            _pq("res12_tt_edges.parquet"),
            _pq("origins_res11.parquet"),
            _pq("targets_0d_point_res11.parquet"),
            _pq("targets_1d_line_res11.parquet"),
            _pq("targets_2d_single_street.parquet"),
            _pq("targets_2d_multi_street.parquet"),
            _pq("elected_nms_poles_res11.parquet"),
        )

    def execute(self) -> None:
        """1. Executes WideFeatureTableRes12Processor and exports/validates both Wide Res 12 Parquets."""
        logger.info(f"Starting Executor: Dual Wide Boolean & Count Feature Tables Res 12 under stage '{self.dag_id}'.")
        try:
            _ = float(self.config[f"{self.dag_id}.min_footprint_pct"])
            _ = self.config[f"{self.dag_id}.wide_isochrone_tuples_cfg_csv"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing required key in {self.dag_id}: {e}") from e

        (
            idx_expr, feat_expr, edges_expr, orig_expr,
            t0d_expr, t1d_expr, t2d_s1_expr, t2d_sn_expr, epoles_expr,
        ) = self._discover_wide12_inputs()
        c_bool = ParquetContractValidator.get_wide_feature_bool_res12_contract()
        c_cnt = ParquetContractValidator.get_wide_feature_count_res12_contract()
        t_bool, t_cnt = "out_wide_feature_bool_res12", "out_wide_feature_count_res12"
        pq_bool = self.out_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = self.out_dir / "wide_feature_count_res12.parquet"

        with self.managed_processor(WideFeatureTableRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            n_tuples = proc.process_wide_tables_res12(
                magnet_index_expr=idx_expr,
                magnet_features_expr=feat_expr,
                tt_edges_expr=edges_expr,
                out_bool_table=t_bool,
                out_count_table=t_cnt,
                origins_res11_expr=orig_expr,
                targets_0d_expr=t0d_expr,
                targets_1d_expr=t1d_expr,
                targets_2d_s1_expr=t2d_s1_expr,
                targets_2d_sn_expr=t2d_sn_expr,
                reports_out_dir=self.out_dir,
                elected_poles_expr=epoles_expr,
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
                f"Successfully built Dual Wide Res 12 Tables ({n_tuples} tuples/groups) -> "
                f"Bool: \033[1;92m{cnt_b}\033[0m | Count: \033[1;92m{cnt_c}\033[0m magnets saved. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="wide_feature_*_res12.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildWideFeatureTableRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
