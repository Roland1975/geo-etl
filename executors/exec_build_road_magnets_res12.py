# executors/exec_build_road_magnets_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_division_store import DIVISION_LEVELS
from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildRoadMagnetsRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 18: 1:N Road Topology, 1:1 H3 Res 12 Road Magnets, 0D Divisions & Highway Access Targets.
    """

    def _discover_road_magnet_inputs(
        self,
    ) -> Tuple[Optional[str], Optional[str], Dict[int, str]]:
        """1. Discovers clipped/filtered road segments and upstream L1..L5 division Parquet inputs."""
        flt_tables = self.discover_upstream_schema_exprs(
            schemas=["transportation_segment"],
            dep_id="filter_entity_store",
        )
        clip_dir = (
            self.inputs_dict["build_entity_clipped_store"]
            if "build_entity_clipped_store" in self.inputs_dict
            else None
        )
        clip_road_pq = (
            (clip_dir / "transportation_segment.parquet")
            if (clip_dir and (clip_dir / "transportation_segment.parquet").exists())
            else self.find_upstream_file("transportation_segment.parquet")
        )
        road_src_expr = (
            f"read_parquet('{clip_road_pq.as_posix()}')"
            if clip_road_pq
            else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else None)
        )

        div_file = self.find_upstream_file("division_h3_res9_bridge.parquet")
        div_bridge_expr = f"read_parquet('{div_file.as_posix()}')" if div_file else None
        div_contours: Dict[int, str] = {}
        for lvl, label, _ in DIVISION_LEVELS:
            c_pq = self.find_upstream_file(f"division_{label}.parquet")
            if c_pq:
                div_contours[lvl] = f"read_parquet('{c_pq.as_posix()}')"

        return road_src_expr, div_bridge_expr, div_contours

    def execute(self) -> None:
        """1. Runs RoadMagnetsRes12Processor and exports/validates the 4 GeoParquet tables."""
        logger.info(f"Starting Executor: Road Topology 1:N & Road Magnets H3 Res 12 under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.road_magnets_cfg_csv"]
            _ = self.config[f"{self.dag_id}.road_densify_step_m"]
            _ = self.config[f"{self.dag_id}.true_intersection_max_dist_m"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        road_src, div_br, div_cts = self._discover_road_magnet_inputs()
        t_topo = "out_road_topology_res12"
        t_mag = "out_road_magnets_res12"
        t_div = "out_div_lookup"
        t_hw = "out_hw_targets"

        pq_topo = self.out_dir / "road_topology_res12.parquet"
        pq_mag = self.out_dir / "road_magnets_res12.parquet"
        pq_div = self.out_dir / "division_lookup.parquet"
        pq_hw = self.out_dir / "highway_access_targets.parquet"

        with self.managed_processor(RoadMagnetsRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_road_magnets_res12(
                road_src, div_br, div_cts,
                t_topo, t_mag, t_div, t_hw, reports_out_dir=self.out_dir,
            )
            c_topo = self.export_and_validate(
                conn, t_topo, pq_topo, ParquetContractValidator.get_road_topology_res12_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12, class_prio, segment_id", strict_row_group=True,
            )
            c_mag = self.export_and_validate(
                conn, t_mag, pq_mag, ParquetContractValidator.get_road_magnets_res12_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="h3_res12", strict_row_group=True,
            )
            c_div = self.export_and_validate(
                conn, t_div, pq_div, ParquetContractValidator.get_division_lookup_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="div_hash_id", strict_row_group=True,
            )
            c_hw = self.export_and_validate(
                conn, t_hw, pq_hw, ParquetContractValidator.get_highway_access_targets_contract(),
                rule_tag="[REG-SUPER-01]", require_misc=False, order_by="target_slug, target_res12", strict_row_group=True,
            )
            logger.info(
                f"Successfully built Road Magnets Res 12 -> \033[1;92m{c_topo}\033[0m topo rows (1:N), "
                f"\033[1;92m{c_mag}\033[0m magnets (1:1), \033[1;92m{c_div}\033[0m div hashes, "
                f"\033[1;92m{c_hw}\033[0m hw targets & \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildRoadMagnetsRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
