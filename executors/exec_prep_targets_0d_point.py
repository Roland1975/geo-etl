# executors/exec_prep_targets_0d_point.py
# VERSION ID: 02

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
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
        """1. Discovers Stage 19 super_magnet_features, Stage 30 origins_res11/map, and Stage 25 elected_nms_poles_res11."""
        snap_dir = (
            self.inputs_dict["snap_facade_entities_res12"]
            if "snap_facade_entities_res12" in self.inputs_dict
            else None
        )
        feat_pq = (
            (snap_dir / "super_magnet_features.parquet")
            if (snap_dir and (snap_dir / "super_magnet_features.parquet").exists())
            else self.find_upstream_file("super_magnet_features.parquet")
        )
        magnet_features_expr = f"read_parquet('{feat_pq.as_posix()}')" if feat_pq else None

        orig_dir = (
            self.inputs_dict["prep_origins_res11"]
            if "prep_origins_res11" in self.inputs_dict
            else None
        )
        orig_pq = (
            (orig_dir / "origins_res11.parquet")
            if (orig_dir and (orig_dir / "origins_res11.parquet").exists())
            else self.find_upstream_file("origins_res11.parquet")
        )
        map_pq = (
            (orig_dir / "origin_res12_to_res11_map.parquet")
            if (orig_dir and (orig_dir / "origin_res12_to_res11_map.parquet").exists())
            else self.find_upstream_file("origin_res12_to_res11_map.parquet")
        )
        origins_res11_expr = f"read_parquet('{orig_pq.as_posix()}')" if orig_pq else None
        origin_map_expr = f"read_parquet('{map_pq.as_posix()}')" if map_pq else None

        pyr_dir = (
            self.inputs_dict["build_pyramid_poles_nms"]
            if "build_pyramid_poles_nms" in self.inputs_dict
            else None
        )
        poles_pq = (
            (pyr_dir / "elected_nms_poles_res11.parquet")
            if (pyr_dir and (pyr_dir / "elected_nms_poles_res11.parquet").exists())
            else self.find_upstream_file("elected_nms_poles_res11.parquet")
        )
        elected_poles_expr = f"read_parquet('{poles_pq.as_posix()}')" if poles_pq else None

        return magnet_features_expr, origins_res11_expr, origin_map_expr, elected_poles_expr

    def execute(self) -> None:
        """1. Runs PrepTargets0dPointProcessor and exports/validates targets_0d_point_res11.parquet."""
        logger.info(f"Starting Executor: Prepare 0D Point Routing Targets Res 11 under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.routing_tuples_cfg_csv"]
            _ = self.config[f"{self.dag_id}.enable_sovereign_hygiene_filter"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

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
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepTargets0dPointExecutor(config, run_dir, dag_id, inputs_dict).execute()
