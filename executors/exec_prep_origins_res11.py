# executors/exec_prep_origins_res11.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_prep_origins_res11 import PrepOriginsRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class PrepOriginsRes11Executor(BaseExecutor):
    """
    [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    DAG Stage 30: H3 Res 12 -> Origin Res 11 Reduction & Directional Offset Map.
    """

    def _discover_prep_origins_inputs(self) -> Tuple[Optional[str], Optional[str]]:
        """1. Discovers Stage 18 road_topology_res12 and Stage 21 super_magnet_index (with fallback on road_magnets_res12)."""
        rm_dir = (
            self.inputs_dict["build_road_magnets_res12"]
            if "build_road_magnets_res12" in self.inputs_dict
            else None
        )
        topo_pq = (
            (rm_dir / "road_topology_res12.parquet")
            if (rm_dir and (rm_dir / "road_topology_res12.parquet").exists())
            else self.find_upstream_file("road_topology_res12.parquet")
        )
        road_topo_expr = f"read_parquet('{topo_pq.as_posix()}')" if topo_pq else None

        daas_dir = (
            self.inputs_dict["build_daas_index_res12"]
            if "build_daas_index_res12" in self.inputs_dict
            else None
        )
        idx_pq = (
            (daas_dir / "super_magnet_index.parquet")
            if (daas_dir and (daas_dir / "super_magnet_index.parquet").exists())
            else self.find_upstream_file("super_magnet_index.parquet")
        )
        if idx_pq is None:
            idx_pq = (
                (rm_dir / "road_magnets_res12.parquet")
                if (rm_dir and (rm_dir / "road_magnets_res12.parquet").exists())
                else self.find_upstream_file("road_magnets_res12.parquet")
            )
        magnets_expr = f"read_parquet('{idx_pq.as_posix()}')" if idx_pq else None

        return road_topo_expr, magnets_expr

    def execute(self) -> None:
        """1. Runs PrepOriginsRes11Processor and exports/validates origins_res11.parquet and origin_res12_to_res11_map.parquet."""
        logger.info(f"Starting Executor: Prepare Origins Res 11 & Offset Map under stage '{self.dag_id}'.")
        try:
            _ = self.config[f"{self.dag_id}.oneway_offset_penalty_factor"]
            _ = self.config[f"{self.dag_id}.max_offset_alert_m"]
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key in {self.dag_id}: {e}"
            ) from e

        road_topo_expr, magnets_expr = self._discover_prep_origins_inputs()
        t_orig = "out_origins_res11"
        t_map = "out_origin_res12_to_res11_map"
        pq_orig = self.out_dir / "origins_res11.parquet"
        pq_map = self.out_dir / "origin_res12_to_res11_map.parquet"

        with self.managed_processor(PrepOriginsRes11Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_origins_res11(
                road_topo_expr,
                magnets_expr,
                t_orig,
                t_map,
                reports_out_dir=self.out_dir,
            )
            c_orig = self.export_and_validate(
                conn,
                t_orig,
                pq_orig,
                ParquetContractValidator.get_origins_res11_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="origin_res11",
                strict_row_group=True,
            )
            c_map = self.export_and_validate(
                conn,
                t_map,
                pq_map,
                ParquetContractValidator.get_origin_res12_to_res11_map_contract(),
                rule_tag="[REG-VAL-05]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully prepared Origins Res 11 -> \033[1;92m{c_orig}\033[0m origins_res11, "
                f"\033[1;92m{c_map}\033[0m res12->res11 map rows & \033[1;92m{len(reports)}\033[0m ASCII reports. | {format_dual_docker_telemetry()}"
            )
            self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    PrepOriginsRes11Executor(config, run_dir, dag_id, inputs_dict).execute()
