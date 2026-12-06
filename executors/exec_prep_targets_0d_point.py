# executors/exec_prep_targets_0d_point.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepTargets0dPointExecutor(BaseExecutor):
    """
    [REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 31: 0D Point Routing Targets (POI, TRANSIT_STOP & NMS_POLE) at H3 Res 11 with Sovereign Hygiene Filter.
    """

    def _discover_targets_0d_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
        """1. Discovers OVERTURE v3 + GTFS magnet features, OVERTURE v3 origins/map, and Stage 25 elected_nms_poles_res11."""
        gtfs_feat = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_features.parquet")
        mag_feats = self.resolve_overture_v3_expr(
            "ov_super_magnet_features.parquet", subdir="morphology", scope="halo", extra_expr=gtfs_feat
        )
        orig_r11 = self.resolve_overture_v3_expr("ov_origins_res11.parquet", subdir="routing", scope="toi")
        orig_map = self.resolve_overture_v3_expr("ov_origin_res12_to_res11_map.parquet", subdir="routing", scope="toi")
        elected_poles = self._resolve_pq("build_pyramid_poles_nms", "elected_nms_poles_res11.parquet")
        return (mag_feats, orig_r11, orig_map, elected_poles)

    def execute(self) -> None:
        """1. Runs PrepTargets0dPointProcessor and exports/validates targets_0d_point_res11.parquet."""
        logger.info(f"Starting Executor: Prepare 0D Point Routing Targets Res 11 under stage '{self.dag_id}'.")
        self.require_config_keys("routing_tuples_cfg_csv", "targets_0d_hygiene_cfg_csv", "enable_sovereign_hygiene_filter")

        mag_feats, orig_r11, orig_map, elected_poles = self._discover_targets_0d_inputs()
        t_0d = "out_targets_0d_point_res11"
        pq_0d = self.out_dir / "targets_0d_point_res11.parquet"

        with self.managed_processor(PrepTargets0dPointProcessor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_targets_0d_point(
                mag_feats,
                orig_r11,
                orig_map,
                t_0d,
                reports_out_dir=self.out_dir,
                elected_poles_expr=elected_poles,
            )
            c_0d = self.export_and_validate(
                conn,
                t_0d,
                pq_0d,
                ParquetContractValidator.get_targets_0d_point_res11_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="target_res11, tuple_slug, entity_id",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared 0D Point Targets Res 11 -> \033[1;92m{c_0d}\033[0m targets "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepTargets0dPointExecutor(config, run_dir, dag_id, inputs_dict).execute()
