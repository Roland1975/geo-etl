# executors/exec_build_pyramid_poles_nms.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_pyramid_poles_nms import BuildPyramidPolesNmsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildPyramidPolesNmsExecutor(BaseExecutor):
    """
    [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage build_pyramid_poles_nms: Multi-Scale Ring-3 Pyramid Scores & Adaptive BE NMS (k=3) Pole Election.
    """

    def _discover_pyramid_poles_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """1. Discovers OVERTURE v3 + GTFS magnet features, super_magnet_index, and OVERTURE v3 ov_origins_res11."""
        gtfs_feat = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_features.parquet")
        mag_feats = self.resolve_overture_v3_expr(
            "ov_super_magnet_features.parquet", subdir="morphology", scope="halo", extra_expr=gtfs_feat
        )
        mag_idx = self._resolve_pq("build_daas_index_res12", "super_magnet_index.parquet")
        ov_orig = self.resolve_overture_v3_expr("ov_origins_res11.parquet", subdir="routing", scope="toi")
        return (mag_feats, mag_idx, ov_orig)

    def execute(self) -> None:
        """1. Runs BuildPyramidPolesNmsProcessor and exports/validates magnet_pyramid_scores_res12 and elected_nms_poles_res11."""
        logger.info(f"Starting Executor: Build Pyramid Poles NMS under stage '{self.dag_id}'.")
        self.require_config_keys(
            "pyramid_strata_nms_cfg_csv", "routing_tuples_cfg_csv", "brands_affluence_cfg_csv"
        )

        mag_feats, mag_idx, orig_r11 = self._discover_pyramid_poles_inputs()
        t_scores = "out_magnet_pyramid_scores_res12"
        t_poles = "out_elected_nms_poles_res11"
        pq_scores = self.out_dir / "magnet_pyramid_scores_res12.parquet"
        pq_poles = self.out_dir / "elected_nms_poles_res11.parquet"

        with self.managed_processor(BuildPyramidPolesNmsProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_pyramid_poles_nms(
                mag_feats,
                mag_idx,
                orig_r11,
                t_scores,
                t_poles,
                reports_out_dir=self.out_dir,
            )
            c_scores = self.export_and_validate(
                conn,
                t_scores,
                pq_scores,
                ParquetContractValidator.get_magnet_pyramid_scores_res12_contract(),
                rule_tag="[REG-VAL-08]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            c_poles = self.export_and_validate(
                conn,
                t_poles,
                pq_poles,
                ParquetContractValidator.get_elected_nms_poles_res11_contract(),
                rule_tag="[REG-VAL-08]",
                require_misc=False,
                order_by="target_res11, pole_stratum_slug, pole_id",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully built Pyramid Poles NMS -> \033[1;92m{c_scores}\033[0m Res 12 magnet scores, "
                f"\033[1;92m{c_poles}\033[0m elected NMS poles & \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildPyramidPolesNmsExecutor(config, run_dir, dag_id, inputs_dict).execute()
